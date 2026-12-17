#!/usr/bin/env python3
"""Train the stage 3 36-class character mini-CNN and export quantised TS weights.

Dev-only: uses numpy (no ML runtime is shipped to the browser). The exported
model is a tiny conv/conv/dense network with pure-TS inference.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "bench"))

from common import CACHE_DIR, progress_bar, write_json  # noqa: E402

CLASSES = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DEFAULT_DATASET = CACHE_DIR / "ocr" / "charset.npz"
DEFAULT_OUTPUT = REPO_ROOT / "src" / "models" / "charMiniCnnModel.ts"
IMAGE_SIZE = 32
DENSE1 = 48
NUM_CLASSES = len(CLASSES)


def salt_val_mask(groups: np.ndarray, val_percent: int) -> np.ndarray:
    unique: Dict[str, bool] = {}
    for group in np.unique(groups):
        digest = hashlib.sha256(f"val|{group}".encode("utf-8")).hexdigest()
        unique[str(group)] = (int(digest[:8], 16) % 100) < val_percent
    return np.asarray([unique[str(group)] for group in groups], dtype=bool)


def pad_same(x: np.ndarray) -> np.ndarray:
    return np.pad(x, ((0, 0), (1, 1), (1, 1), (0, 0)), mode="constant")


def windows_3x3(x_padded: np.ndarray) -> np.ndarray:
    # x_padded: (B, H+2, W+2, C) -> (B, H, W, C, 3, 3)
    windows = np.lib.stride_tricks.sliding_window_view(
        x_padded, (3, 3), axis=(1, 2)
    )
    return windows  # shape (B, H, W, C, 3, 3)


def conv_forward(
    x: np.ndarray, weight: np.ndarray, bias: np.ndarray
) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
    # x: (B, H, W, Cin), weight: (Cout, Cin, 3, 3)
    b, h, w, cin = x.shape
    cout = weight.shape[0]
    padded = pad_same(x)
    windows = windows_3x3(padded)
    cols = windows.reshape(b * h * w, cin * 9)
    w_mat = weight.reshape(cout, cin * 9).T
    out = (cols @ w_mat).reshape(b, h, w, cout) + bias
    return out, {"cols": cols, "w_mat": w_mat, "shape": np.array(x.shape)}


def conv_backward(
    grad_out: np.ndarray, cache: Dict[str, np.ndarray]
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    b, h, w, cout = grad_out.shape
    x_shape = tuple(int(v) for v in cache["shape"])
    cin = x_shape[3]
    grad_cols = grad_out.reshape(b * h * w, cout)
    grad_w = (cache["cols"].T @ grad_cols)  # (Cin*9, Cout)
    grad_w = grad_w.T.reshape(cout, cin, 3, 3)
    grad_b = grad_cols.sum(axis=0)
    grad_col = grad_cols @ cache["w_mat"].T
    grad_col = grad_col.reshape(b, h, w, cin, 3, 3)
    grad_x = np.zeros((b, h + 2, w + 2, cin), dtype=np.float32)
    for ky in range(3):
        for kx in range(3):
            grad_x[:, ky : ky + h, kx : kx + w, :] += grad_col[:, :, :, :, ky, kx]
    return grad_x[:, 1 : h + 1, 1 : w + 1, :], grad_w, grad_b


def maxpool2_forward(x: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    b, h, w, c = x.shape
    reshaped = x.reshape(b, h // 2, 2, w // 2, 2, c)
    flat = reshaped.transpose(0, 1, 3, 5, 2, 4).reshape(b, h // 2, w // 2, c, 4)
    indices = flat.argmax(axis=-1)
    out = np.take_along_axis(flat, indices[..., None], axis=-1)[..., 0]
    mask = np.zeros((b, h, w, c), dtype=np.float32)
    bs, ys, xs, cs = np.indices(indices.shape)
    dy = indices // 2
    dx = indices % 2
    mask[bs, ys * 2 + dy, xs * 2 + dx, cs] = 1.0
    return out, mask


def maxpool2_backward(
    grad_out: np.ndarray, mask: np.ndarray, input_shape: Tuple[int, int, int, int]
) -> np.ndarray:
    b, h, w, c = input_shape
    expanded = grad_out[:, :, None, :, None, :]
    reshaped_mask = mask.reshape(b, h // 2, 2, w // 2, 2, c)
    return (reshaped_mask * expanded).reshape(b, h, w, c)


class Model:
    def __init__(self, seed: int = 42) -> None:
        rng = np.random.default_rng(seed)
        self.params: Dict[str, np.ndarray] = {
            "conv1_w": (rng.standard_normal((4, 1, 3, 3)) * 0.15).astype(np.float32),
            "conv1_b": np.zeros(4, dtype=np.float32),
            "conv2_w": (rng.standard_normal((8, 4, 3, 3)) * 0.12).astype(np.float32),
            "conv2_b": np.zeros(8, dtype=np.float32),
            "dense1_w": (
                rng.standard_normal((8 * 8 * 8, DENSE1)) * np.sqrt(2.0 / (8 * 8 * 8))
            ).astype(np.float32),
            "dense1_b": np.zeros(DENSE1, dtype=np.float32),
            "dense2_w": (
                rng.standard_normal((DENSE1, NUM_CLASSES)) * np.sqrt(2.0 / DENSE1)
            ).astype(np.float32),
            "dense2_b": np.zeros(NUM_CLASSES, dtype=np.float32),
        }
        self.m = {key: np.zeros_like(value) for key, value in self.params.items()}
        self.v = {key: np.zeros_like(value) for key, value in self.params.items()}
        self.step = 0

    def forward(self, x: np.ndarray) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
        p = self.params
        conv1_pre, conv1_cache = conv_forward(x, p["conv1_w"], p["conv1_b"])
        conv1 = np.maximum(conv1_pre, 0)
        pool1, pool1_mask = maxpool2_forward(conv1)
        conv2_pre, conv2_cache = conv_forward(pool1, p["conv2_w"], p["conv2_b"])
        conv2 = np.maximum(conv2_pre, 0)
        pool2, pool2_mask = maxpool2_forward(conv2)
        flat = pool2.reshape(pool2.shape[0], -1)
        dense1_pre = flat @ p["dense1_w"] + p["dense1_b"]
        dense1 = np.maximum(dense1_pre, 0)
        logits = dense1 @ p["dense2_w"] + p["dense2_b"]
        logits -= logits.max(axis=1, keepdims=True)
        exp = np.exp(logits)
        probs = exp / exp.sum(axis=1, keepdims=True)
        cache = {
            "conv1_pre": conv1_pre,
            "pool1": pool1,
            "conv2_pre": conv2_pre,
            "pool2": pool2,
            "flat": flat,
            "dense1_pre": dense1_pre,
            "dense1": dense1,
            "conv1_cache": conv1_cache,
            "conv2_cache": conv2_cache,
            "pool1_mask": pool1_mask,
            "pool2_mask": pool2_mask,
        }
        return probs, cache

    def backward(
        self,
        x: np.ndarray,
        y: np.ndarray,
        probs: np.ndarray,
        cache: Dict[str, np.ndarray],
        class_weights: np.ndarray,
    ) -> Dict[str, np.ndarray]:
        p = self.params
        batch = x.shape[0]
        grad_logits = probs.copy()
        grad_logits[np.arange(batch), y] -= 1.0
        grad_logits *= (class_weights[y][:, None] / batch).astype(np.float32)

        grads: Dict[str, np.ndarray] = {}
        grads["dense2_w"] = cache["dense1"].T @ grad_logits
        grads["dense2_b"] = grad_logits.sum(axis=0)
        grad_dense1 = grad_logits @ p["dense2_w"].T
        grad_dense1 *= (cache["dense1_pre"] > 0).astype(np.float32)
        grads["dense1_w"] = cache["flat"].T @ grad_dense1
        grads["dense1_b"] = grad_dense1.sum(axis=0)
        grad_flat = grad_dense1 @ p["dense1_w"].T
        grad_pool2 = grad_flat.reshape(cache["pool2"].shape)
        grad_conv2 = maxpool2_backward(
            grad_pool2, cache["pool2_mask"], cache["conv2_pre"].shape
        )
        grad_conv2 *= (cache["conv2_pre"] > 0).astype(np.float32)
        grad_pool1, grads["conv2_w"], grads["conv2_b"] = conv_backward(
            grad_conv2, cache["conv2_cache"]
        )
        grad_conv1 = maxpool2_backward(
            grad_pool1, cache["pool1_mask"], cache["conv1_pre"].shape
        )
        grad_conv1 *= (cache["conv1_pre"] > 0).astype(np.float32)
        _, grads["conv1_w"], grads["conv1_b"] = conv_backward(
            grad_conv1, cache["conv1_cache"]
        )
        return grads

    def adam_step(self, grads: Dict[str, np.ndarray], lr: float) -> None:
        self.step += 1
        beta1, beta2, eps = 0.9, 0.999, 1e-8
        correction1 = 1.0 - beta1**self.step
        correction2 = 1.0 - beta2**self.step
        for key, grad in grads.items():
            self.m[key] = beta1 * self.m[key] + (1 - beta1) * grad
            self.v[key] = beta2 * self.v[key] + (1 - beta2) * (grad * grad)
            moment = self.m[key] / correction1
            velocity = self.v[key] / correction2
            self.params[key] -= lr * moment / (np.sqrt(velocity) + eps)


def augment_batch(batch: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    # Small random shifts (up to 2px) with zero fill; glyphs are centred with 2px padding.
    shifted = batch.copy()
    for index in range(batch.shape[0]):
        dy = int(rng.integers(-2, 3))
        dx = int(rng.integers(-2, 3))
        if dy == 0 and dx == 0:
            continue
        src = batch[index]
        canvas = np.zeros_like(src)
        y0_src = max(0, -dy)
        y0_dst = max(0, dy)
        h = IMAGE_SIZE - abs(dy)
        x0_src = max(0, -dx)
        x0_dst = max(0, dx)
        w = IMAGE_SIZE - abs(dx)
        canvas[y0_dst : y0_dst + h, x0_dst : x0_dst + w] = src[
            y0_src : y0_src + h, x0_src : x0_src + w
        ]
        shifted[index] = canvas
    return shifted


def evaluate(
    model: Model, x: np.ndarray, y: np.ndarray, batch_size: int = 256
) -> Tuple[float, float]:
    if x.shape[0] == 0:
        return 0.0, 0.0
    correct = 0
    loss = 0.0
    for start in range(0, x.shape[0], batch_size):
        xb = x[start : start + batch_size]
        yb = y[start : start + batch_size]
        probs, _ = model.forward(xb)
        correct += int((probs.argmax(axis=1) == yb).sum())
        loss += float(-np.log(np.clip(probs[np.arange(len(yb)), yb], 1e-9, 1.0)).sum())
    return correct / x.shape[0], loss / x.shape[0]


def quantize_tensor(tensor: np.ndarray) -> Tuple[float, str]:
    max_abs = float(np.max(np.abs(tensor)))
    scale = max_abs / 127.0 if max_abs > 0 else 1.0
    quantized = np.clip(np.round(tensor / scale), -127, 127).astype(np.int8)
    encoded = base64.b64encode(quantized.tobytes()).decode("ascii")
    return scale, encoded


def export_ts(model: Model, path: Path, metadata: dict) -> int:
    tensors = {
        "conv1": model.params["conv1_w"],
        "conv2": model.params["conv2_w"],
        "dense1": model.params["dense1_w"],
        "dense2": model.params["dense2_w"],
    }
    biases = {
        "conv1": model.params["conv1_b"],
        "conv2": model.params["conv2_b"],
        "dense1": model.params["dense1_b"],
        "dense2": model.params["dense2_b"],
    }
    lines = [
        "// Generated by scripts/ocr/train_mini_cnn.py. Do not edit by hand.",
        "// Quantised int8 weights (per-tensor scale) for the stage 3 character mini-CNN.",
        f"export const CHAR_CLASSES = '{CLASSES}';",
        "export const MINI_CNN_META = " + json.dumps(metadata, ensure_ascii=False, sort_keys=True) + " as const;",
        "export const MINI_CNN_MODEL = {",
    ]
    for name, tensor in tensors.items():
        scale, encoded = quantize_tensor(tensor)
        lines.append(f"  {name}: {{ scale: {scale:.10g}, shape: {list(tensor.shape)}, data: '{encoded}' }},")
    lines.append("  biases: {")
    for name, bias in biases.items():
        lines.append(f"    {name}: {[round(float(v), 8) for v in bias]},")
    lines.append("  },")
    lines.append("} as const;")
    content = "\n".join(lines) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return len(content.encode("utf-8"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train stage 3 character mini-CNN")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=0.0015)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--val-percent", type=int, default=15)
    parser.add_argument("--stats", type=Path, default=None)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    data = np.load(args.dataset)
    x_raw = data["x"].astype(np.float32).reshape(-1, IMAGE_SIZE, IMAGE_SIZE)
    y_all = data["y"].astype(np.int64)
    groups = data["groups"]
    val_mask = salt_val_mask(groups, args.val_percent)
    x_train, y_train = x_raw[~val_mask], y_all[~val_mask]
    x_val, y_val = x_raw[val_mask], y_all[val_mask]
    if x_train.shape[0] == 0:
        raise SystemExit("Empty training split")
    counts = np.bincount(y_train, minlength=NUM_CLASSES).astype(np.float32)
    class_weights = np.sqrt(counts.sum() / (np.maximum(counts, 1.0) * NUM_CLASSES))
    class_weights /= class_weights.mean()

    print(
        f"Training mini-CNN on {x_train.shape[0]} train glyphs / {x_val.shape[0]} val glyphs "
        f"({x_train.shape[0] * 3} images after augmentation is not materialized)"
    )
    rng = np.random.default_rng(args.seed)
    model = Model(args.seed)
    best_accuracy = -1.0
    best_params = {key: value.copy() for key, value in model.params.items()}
    history: List[dict] = []
    started = time.monotonic()

    for epoch in range(1, args.epochs + 1):
        order = rng.permutation(x_train.shape[0])
        batches = max(1, int(np.ceil(x_train.shape[0] / args.batch_size)))
        epoch_loss = 0.0
        with progress_bar(batches, f"epoch {epoch}/{args.epochs}", unit="batch") as bar:
            for batch_index in range(batches):
                idx = order[batch_index * args.batch_size : (batch_index + 1) * args.batch_size]
                xb = augment_batch(x_train[idx], rng)[..., None]
                yb = y_train[idx]
                probs, cache = model.forward(xb)
                batch_loss = float(
                    -np.log(np.clip(probs[np.arange(len(yb)), yb], 1e-9, 1.0)).mean()
                )
                epoch_loss += batch_loss
                grads = model.backward(xb, yb, probs, cache, class_weights)
                model.adam_step(grads, args.lr)
                bar.update(1)
        train_accuracy = float(
            (model.forward(x_train[: min(2000, len(x_train))][..., None])[0].argmax(axis=1)
             == y_train[: min(2000, len(y_train))]).mean()
        )
        val_accuracy, val_loss = evaluate(
            model, x_val[..., None] if x_val.size else x_val, y_val
        )
        epoch_info = {
            "epoch": epoch,
            "loss": round(epoch_loss / batches, 4),
            "trainSampleAccuracy": round(train_accuracy, 4),
            "valAccuracy": round(val_accuracy, 4),
            "valLoss": round(val_loss, 4),
        }
        history.append(epoch_info)
        print(json.dumps(epoch_info))
        if val_accuracy > best_accuracy:
            best_accuracy = val_accuracy
            best_params = {key: value.copy() for key, value in model.params.items()}

    model.params = best_params
    elapsed = time.monotonic() - started
    metadata = {
        "classes": CLASSES,
        "imageSize": IMAGE_SIZE,
        "dense1": DENSE1,
        "valAccuracy": round(best_accuracy, 4),
        "trainGlyphs": int(x_train.shape[0]),
        "valGlyphs": int(x_val.shape[0]),
        "epochs": args.epochs,
        "elapsedSeconds": round(elapsed, 1),
    }
    output_size = export_ts(model, args.output, metadata)
    stats_path = args.stats or args.output.with_suffix(".stats.json")
    write_json(
        stats_path,
        {
            "metadata": metadata,
            "history": history,
            "classWeights": {
                char: round(float(class_weights[index]), 4)
                for index, char in enumerate(CLASSES)
            },
            "output": str(args.output),
            "outputBytes": output_size,
        },
    )
    print(
        f"Exported {args.output} ({output_size} bytes), best val accuracy {best_accuracy:.3f} "
        f"in {elapsed:.1f}s"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        raise SystemExit(130)
