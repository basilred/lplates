#!/usr/bin/env python3
"""Train the stage 6 stronger character mini-CNN and export quantised TS weights.

Dev-only: numpy training, pure-TS inference in the browser. Uses real train
groups (salted val split) plus optional synthetic glyphs for missing/rare
characters (never used for validation).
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
DEFAULT_DATASET = CACHE_DIR / "ocr" / "charset_v2.npz"
DEFAULT_SYNTHETIC = CACHE_DIR / "ocr" / "synthetic_v2.npz"
DEFAULT_OUTPUT = REPO_ROOT / "src" / "models" / "charMiniCnnModel.ts"
IMAGE_SIZE = 32
DENSE1 = 128
NUM_CLASSES = len(CLASSES)
CONV_CHANNELS = (16, 32, 48)


def salt_val_mask(groups: np.ndarray, val_percent: int) -> np.ndarray:
    unique: Dict[str, bool] = {}
    for group in np.unique(groups):
        digest = hashlib.sha256(f"val|{group}".encode("utf-8")).hexdigest()
        unique[str(group)] = (int(digest[:8], 16) % 100) < val_percent
    return np.asarray([unique[str(group)] for group in groups], dtype=bool)


def pad_same(x: np.ndarray) -> np.ndarray:
    return np.pad(x, ((0, 0), (1, 1), (1, 1), (0, 0)), mode="constant")


def windows_3x3(x_padded: np.ndarray) -> np.ndarray:
    return np.lib.stride_tricks.sliding_window_view(x_padded, (3, 3), axis=(1, 2))


def conv_forward(x: np.ndarray, weight: np.ndarray, bias: np.ndarray) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
    b, h, w, cin = x.shape
    cout = weight.shape[0]
    windows = windows_3x3(pad_same(x))
    cols = windows.reshape(b * h * w, cin * 9)
    w_mat = weight.reshape(cout, cin * 9).T
    out = (cols @ w_mat).reshape(b, h, w, cout) + bias
    return out, {"cols": cols, "w_mat": w_mat, "shape": np.array(x.shape)}


def conv_backward(grad_out: np.ndarray, cache: Dict[str, np.ndarray]) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    b, h, w, cout = grad_out.shape
    x_shape = tuple(int(v) for v in cache["shape"])
    cin = x_shape[3]
    grad_cols = grad_out.reshape(b * h * w, cout)
    grad_w = (cache["cols"].T @ grad_cols).T.reshape(cout, cin, 3, 3)
    grad_b = grad_cols.sum(axis=0)
    grad_col = (grad_cols @ cache["w_mat"].T).reshape(b, h, w, cin, 3, 3)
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
    mask[bs, ys * 2 + indices // 2, xs * 2 + indices % 2, cs] = 1.0
    return out, mask


def maxpool2_backward(grad_out: np.ndarray, mask: np.ndarray, input_shape: Tuple[int, int, int, int]) -> np.ndarray:
    b, h, w, c = input_shape
    expanded = grad_out[:, :, None, :, None, :]
    reshaped_mask = mask.reshape(b, h // 2, 2, w // 2, 2, c)
    return (reshaped_mask * expanded).reshape(b, h, w, c)


def init_params(seed: int) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    c1, c2, c3 = CONV_CHANNELS
    return {
        "conv1_w": (rng.standard_normal((c1, 1, 3, 3)) * 0.15).astype(np.float32),
        "conv1_b": np.zeros(c1, dtype=np.float32),
        "conv2_w": (rng.standard_normal((c2, c1, 3, 3)) * 0.12).astype(np.float32),
        "conv2_b": np.zeros(c2, dtype=np.float32),
        "conv3_w": (rng.standard_normal((c3, c2, 3, 3)) * 0.1).astype(np.float32),
        "conv3_b": np.zeros(c3, dtype=np.float32),
        "dense1_w": (rng.standard_normal((4 * 4 * c3, DENSE1)) * np.sqrt(2.0 / (4 * 4 * c3))).astype(np.float32),
        "dense1_b": np.zeros(DENSE1, dtype=np.float32),
        "dense2_w": (rng.standard_normal((DENSE1, NUM_CLASSES)) * np.sqrt(2.0 / DENSE1)).astype(np.float32),
        "dense2_b": np.zeros(NUM_CLASSES, dtype=np.float32),
    }


class Model:
    def __init__(self, seed: int = 42) -> None:
        self.params = init_params(seed)
        self.m = {key: np.zeros_like(value) for key, value in self.params.items()}
        self.v = {key: np.zeros_like(value) for key, value in self.params.items()}
        self.step = 0

    def forward(self, x: np.ndarray) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
        p = self.params
        c1_pre, c1_cache = conv_forward(x, p["conv1_w"], p["conv1_b"])
        c1 = np.maximum(c1_pre, 0)
        p1, p1_mask = maxpool2_forward(c1)
        c2_pre, c2_cache = conv_forward(p1, p["conv2_w"], p["conv2_b"])
        c2 = np.maximum(c2_pre, 0)
        p2, p2_mask = maxpool2_forward(c2)
        c3_pre, c3_cache = conv_forward(p2, p["conv3_w"], p["conv3_b"])
        c3 = np.maximum(c3_pre, 0)
        p3, p3_mask = maxpool2_forward(c3)
        flat = p3.reshape(p3.shape[0], -1)
        d1_pre = flat @ p["dense1_w"] + p["dense1_b"]
        d1 = np.maximum(d1_pre, 0)
        logits = d1 @ p["dense2_w"] + p["dense2_b"]
        logits -= logits.max(axis=1, keepdims=True)
        exp = np.exp(logits)
        probs = exp / exp.sum(axis=1, keepdims=True)
        return probs, {
            "c1_pre": c1_pre, "c1_cache": c1_cache, "p1": p1, "p1_mask": p1_mask,
            "c2_pre": c2_pre, "c2_cache": c2_cache, "p2": p2, "p2_mask": p2_mask,
            "c3_pre": c3_pre, "c3_cache": c3_cache, "p3": p3, "p3_mask": p3_mask,
            "flat": flat, "d1_pre": d1_pre, "d1": d1,
        }

    def backward(self, x: np.ndarray, y: np.ndarray, probs: np.ndarray, cache: Dict[str, np.ndarray], class_weights: np.ndarray, label_smoothing: float = 0.05) -> Dict[str, np.ndarray]:
        p = self.params
        batch = x.shape[0]
        grad_logits = probs - (1.0 - label_smoothing) * np.eye(NUM_CLASSES, dtype=np.float32)[y] - label_smoothing / NUM_CLASSES
        grad_logits *= (class_weights[y][:, None] / batch).astype(np.float32)
        grads: Dict[str, np.ndarray] = {}
        grads["dense2_w"] = cache["d1"].T @ grad_logits
        grads["dense2_b"] = grad_logits.sum(axis=0)
        grad_d1 = grad_logits @ p["dense2_w"].T
        grad_d1 *= (cache["d1_pre"] > 0).astype(np.float32)
        grads["dense1_w"] = cache["flat"].T @ grad_d1
        grads["dense1_b"] = grad_d1.sum(axis=0)
        grad_flat = grad_d1 @ p["dense1_w"].T
        grad_p3 = maxpool2_backward(grad_flat.reshape(cache["p3"].shape), cache["p3_mask"], cache["c3_pre"].shape)
        grad_p3 *= (cache["c3_pre"] > 0).astype(np.float32)
        grad_p2, grads["conv3_w"], grads["conv3_b"] = conv_backward(grad_p3, cache["c3_cache"])
        grad_p2 = maxpool2_backward(grad_p2, cache["p2_mask"], cache["c2_pre"].shape)
        grad_p2 *= (cache["c2_pre"] > 0).astype(np.float32)
        grad_p1, grads["conv2_w"], grads["conv2_b"] = conv_backward(grad_p2, cache["c2_cache"])
        grad_p1 = maxpool2_backward(grad_p1, cache["p1_mask"], cache["c1_pre"].shape)
        grad_p1 *= (cache["c1_pre"] > 0).astype(np.float32)
        _, grads["conv1_w"], grads["conv1_b"] = conv_backward(grad_p1, cache["c1_cache"])
        return grads

    def adam_step(self, grads: Dict[str, np.ndarray], lr: float) -> None:
        self.step += 1
        beta1, beta2, eps = 0.9, 0.999, 1e-8
        c1 = 1.0 - beta1**self.step
        c2 = 1.0 - beta2**self.step
        for key, grad in grads.items():
            self.m[key] = beta1 * self.m[key] + (1 - beta1) * grad
            self.v[key] = beta2 * self.v[key] + (1 - beta2) * (grad * grad)
            self.params[key] -= lr * (self.m[key] / c1) / (np.sqrt(self.v[key] / c2) + eps)


def augment_batch(batch: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    shifted = batch.copy()
    for index in range(batch.shape[0]):
        dy = int(rng.integers(-2, 3))
        dx = int(rng.integers(-2, 3))
        if dy == 0 and dx == 0:
            continue
        src = batch[index]
        canvas = np.zeros_like(src)
        h = IMAGE_SIZE - abs(dy)
        w = IMAGE_SIZE - abs(dx)
        y0s, y0d = max(0, -dy), max(0, dy)
        x0s, x0d = max(0, -dx), max(0, dx)
        canvas[y0d : y0d + h, x0d : x0d + w] = src[y0s : y0s + h, x0s : x0s + w]
        shifted[index] = canvas
    return shifted


def predict_probs(model: Model, x: np.ndarray, batch_size: int = 256) -> np.ndarray:
    if x.shape[0] == 0:
        return np.zeros((0, NUM_CLASSES), dtype=np.float32)
    chunks = []
    for start in range(0, x.shape[0], batch_size):
        probs, _ = model.forward(x[start : start + batch_size])
        chunks.append(probs)
    return np.concatenate(chunks, axis=0)


def evaluate_arrays(model: Model, x: np.ndarray, y: np.ndarray) -> Tuple[float, float, np.ndarray]:
    if x.shape[0] == 0:
        return 0.0, 0.0, np.zeros((0, NUM_CLASSES), dtype=np.float32)
    probs = predict_probs(model, x)
    pred = probs.argmax(axis=1)
    accuracy = float((pred == y).mean())
    loss = float(-np.log(np.clip(probs[np.arange(len(y)), y], 1e-9, 1.0)).mean())
    return accuracy, loss, probs


def calibrate_temperature(probs: np.ndarray, y: np.ndarray) -> float:
    if len(y) == 0:
        return 1.0
    logp = np.log(np.clip(probs, 1e-9, 1.0))
    best_t, best_loss = 1.0, float("inf")
    for temp in np.linspace(0.5, 2.0, 31):
        scaled = logp / temp
        scaled -= scaled.max(axis=1, keepdims=True)
        exp = np.exp(scaled)
        cal = exp / exp.sum(axis=1, keepdims=True)
        loss = float(-np.log(np.clip(cal[np.arange(len(y)), y], 1e-9, 1.0)).mean())
        if loss < best_loss:
            best_loss, best_t = loss, float(temp)
    return round(best_t, 3)


def quantize_model(params: Dict[str, np.ndarray]) -> Tuple[Dict[str, float], Dict[str, np.ndarray]]:
    scales: Dict[str, float] = {}
    dequant: Dict[str, np.ndarray] = {}
    for key, tensor in params.items():
        if key.endswith("_b"):
            dequant[key] = tensor.copy()
            continue
        max_abs = float(np.max(np.abs(tensor)))
        scale = max_abs / 127.0 if max_abs > 0 else 1.0
        q = np.clip(np.round(tensor / scale), -127, 127).astype(np.int8)
        scales[key] = scale
        dequant[key] = (q.astype(np.float32) * scale).astype(np.float32)
    return scales, dequant


def export_ts(params: Dict[str, np.ndarray], path: Path, metadata: dict) -> int:
    lines = [
        "// Generated by scripts/ocr/train_mini_cnn.py. Do not edit by hand.",
        "// Quantised int8 weights (per-tensor scale) for the stronger stage 6 mini-CNN.",
        f"export const CHAR_CLASSES = '{CLASSES}';",
        "export const MINI_CNN_META = " + json.dumps(metadata, ensure_ascii=False, sort_keys=True) + " as const;",
        "export const MINI_CNN_MODEL = {",
    ]
    for name, key in [("conv1", "conv1_w"), ("conv2", "conv2_w"), ("conv3", "conv3_w"), ("dense1", "dense1_w"), ("dense2", "dense2_w")]:
        tensor = params[key]
        max_abs = float(np.max(np.abs(tensor)))
        scale = max_abs / 127.0 if max_abs > 0 else 1.0
        q = np.clip(np.round(tensor / scale), -127, 127).astype(np.int8)
        encoded = base64.b64encode(q.tobytes()).decode("ascii")
        lines.append(f"  {name}: {{ scale: {scale:.10g}, shape: {list(tensor.shape)}, data: '{encoded}' }},")
    lines.append("  biases: {")
    for name, key in [("conv1", "conv1_b"), ("conv2", "conv2_b"), ("conv3", "conv3_b"), ("dense1", "dense1_b"), ("dense2", "dense2_b")]:
        lines.append(f"    {name}: {[round(float(v), 8) for v in params[key]]},")
    lines.append("  },")
    lines.append("} as const;")
    content = "\n".join(lines) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return len(content.encode("utf-8"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train stage 6 character mini-CNN")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--synthetic", type=Path, default=DEFAULT_SYNTHETIC)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=192)
    parser.add_argument("--lr", type=float, default=0.0015)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--patience", type=int, default=4, help="Early stopping patience in epochs")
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
    synthetic_count = 0
    if args.synthetic and args.synthetic.exists():
        synth = np.load(args.synthetic)
        sx = synth["x"].astype(np.float32).reshape(-1, IMAGE_SIZE, IMAGE_SIZE)
        sy = synth["y"].astype(np.int64)
        x_train = np.concatenate([x_train, sx], axis=0)
        y_train = np.concatenate([y_train, sy], axis=0)
        synthetic_count = int(sx.shape[0])
    if x_train.shape[0] == 0:
        raise SystemExit("Empty training split")
    counts = np.bincount(y_train, minlength=NUM_CLASSES).astype(np.float32)
    class_weights = np.sqrt(counts.sum() / (np.maximum(counts, 1.0) * NUM_CLASSES))
    class_weights /= class_weights.mean()
    print(f"Training mini-CNN v2 on {x_train.shape[0]} train glyphs (synthetic {synthetic_count}) / {x_val.shape[0]} real val glyphs")

    rng = np.random.default_rng(args.seed)
    model = Model(args.seed)
    best_accuracy = -1.0
    best_epoch = 0
    stale_epochs = 0
    best_params = {key: value.copy() for key, value in model.params.items()}
    history: List[dict] = []
    started = time.monotonic()
    for epoch in range(1, args.epochs + 1):
        order = rng.permutation(x_train.shape[0])
        batches = max(1, int(np.ceil(x_train.shape[0] / args.batch_size)))
        epoch_loss = 0.0
        lr = args.lr * max(0.25, 1.0 - 0.07 * (epoch - 1))
        with progress_bar(batches, f"epoch {epoch}/{args.epochs}", unit="batch") as bar:
            for batch_index in range(batches):
                idx = order[batch_index * args.batch_size : (batch_index + 1) * args.batch_size]
                xb = augment_batch(x_train[idx], rng)[..., None]
                yb = y_train[idx]
                probs, cache = model.forward(xb)
                epoch_loss += float(-np.log(np.clip(probs[np.arange(len(yb)), yb], 1e-9, 1.0)).mean())
                grads = model.backward(xb, yb, probs, cache, class_weights)
                model.adam_step(grads, lr)
                bar.update(1)
        sample_n = min(3000, len(x_train))
        sample_acc = float((model.forward(x_train[:sample_n][..., None])[0].argmax(axis=1) == y_train[:sample_n]).mean())
        val_accuracy, val_loss, _ = evaluate_arrays(model, x_val[..., None] if x_val.size else x_val, y_val)
        info = {"epoch": epoch, "loss": round(epoch_loss / batches, 4), "trainSampleAccuracy": round(sample_acc, 4), "valAccuracy": round(val_accuracy, 4), "valLoss": round(val_loss, 4)}
        history.append(info)
        print(json.dumps(info))
        if val_accuracy > best_accuracy + 1e-5:
            best_accuracy = val_accuracy
            best_epoch = epoch
            stale_epochs = 0
            best_params = {key: value.copy() for key, value in model.params.items()}
        else:
            stale_epochs += 1
            if args.patience > 0 and stale_epochs >= args.patience:
                print(f"Early stopping at epoch {epoch} (best epoch {best_epoch})")
                break

    model.params = best_params
    val_accuracy, val_loss, val_probs = evaluate_arrays(model, x_val[..., None] if x_val.size else x_val, y_val)
    temperature = calibrate_temperature(val_probs, y_val)
    val_pred = val_probs.argmax(axis=1) if len(y_val) else np.array([], dtype=np.int64)
    confusion = np.zeros((NUM_CLASSES, NUM_CLASSES), dtype=np.int64)
    for truth, pred in zip(y_val, val_pred):
        confusion[int(truth), int(pred)] += 1
    val_support = {CLASSES[i]: int(confusion[i].sum()) for i in range(NUM_CLASSES)}
    per_class_recall = {
        CLASSES[i]: round(float(confusion[i, i] / max(1, confusion[i].sum())), 4)
        for i in range(NUM_CLASSES)
    }
    confidence_stats = {
        "correctP50": round(float(np.median(val_probs[val_pred == y_val].max(axis=1))) if np.any(val_pred == y_val) else 0.0, 4),
        "incorrectP50": round(float(np.median(val_probs[val_pred != y_val].max(axis=1))) if np.any(val_pred != y_val) else 0.0, 4),
    } if len(y_val) else {"correctP50": 0.0, "incorrectP50": 0.0}

    scales, dequant_params = quantize_model(model.params)
    q_model = Model(args.seed)
    q_model.params = dequant_params
    q_accuracy, q_loss, _ = evaluate_arrays(q_model, x_val[..., None] if x_val.size else x_val, y_val)
    elapsed = time.monotonic() - started
    metadata = {
        "modelVersion": "mini-cnn-v2",
        "architecture": "3conv-int8",
        "classes": CLASSES,
        "imageSize": IMAGE_SIZE,
        "dense1": DENSE1,
        "convChannels": list(CONV_CHANNELS),
        "temperature": temperature,
        "valAccuracy": round(val_accuracy, 4),
        "quantizedValAccuracy": round(q_accuracy, 4),
        "trainGlyphs": int(x_train.shape[0]),
        "syntheticGlyphs": synthetic_count,
        "valGlyphs": int(x_val.shape[0]),
        "epochs": args.epochs,
        "bestEpoch": best_epoch,
        "elapsedSeconds": round(elapsed, 1),
    }
    output_size = export_ts(model.params, args.output, metadata)
    stats_path = args.stats or args.output.with_suffix(".stats.json")
    write_json(stats_path, {
        "metadata": metadata,
        "history": history,
        "classWeights": {char: round(float(class_weights[i]), 4) for i, char in enumerate(CLASSES)},
        "perClassRecall": per_class_recall,
        "valSupport": val_support,
        "confusionMatrix": confusion.tolist(),
        "confidenceStats": confidence_stats,
        "quantizedScales": scales,
        "output": str(args.output),
        "outputBytes": output_size,
    })
    print(f"Exported {args.output} ({output_size} bytes), val accuracy {val_accuracy:.3f}, quantized {q_accuracy:.3f}, T={temperature} in {elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        raise SystemExit(130)
