#!/usr/bin/env python3
"""Calibrate precision-first stable thresholds on the validation split only.

The script reconstructs the quantised mini-CNN from src/models (or takes the
generated TS weights), runs the same probabilistic format-constrained decoder
as the browser on held-out validation plate groups, and records a
precision/recall curve for stable confidence/margin thresholds. The eval corpus
is never used here.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "bench"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ocr"))

from common import CACHE_DIR, write_json  # noqa: E402
from train_mini_cnn import (  # noqa: E402
    CLASSES,
    IMAGE_SIZE,
    Model,
    NUM_CLASSES,
    predict_probs,
    salt_val_mask,
)

DEFAULT_DATASET = CACHE_DIR / "ocr" / "charset_v2.npz"
DEFAULT_MODEL = REPO_ROOT / "src" / "models" / "charMiniCnnModel.ts"
DEFAULT_FORMATS = REPO_ROOT / "bench" / "formats.yaml"
DEFAULT_OUT = REPO_ROOT / "src" / "models" / "charMiniCnnModel.calibration.json"


def parse_model_ts(path: Path) -> Tuple[Dict[str, np.ndarray], dict]:
    source = path.read_text(encoding="utf-8")
    meta_match = re.search(r"export const MINI_CNN_META = (\{.*?\}) as const;", source)
    if not meta_match:
        raise SystemExit(f"MINI_CNN_META not found in {path}")
    meta = json.loads(meta_match.group(1))
    params: Dict[str, np.ndarray] = {}
    for name in ("conv1", "conv2", "conv3", "dense1", "dense2"):
        match = re.search(
            rf"  {name}: \{{ scale: ([^,]+), shape: (\[[^\]]*\]), data: '([^']*)' \}},",
            source,
        )
        if not match:
            raise SystemExit(f"Layer {name} not found in {path}")
        scale = float(match.group(1))
        shape = tuple(json.loads(match.group(2)))
        raw = base64.b64decode(match.group(3))
        quantized = np.frombuffer(raw, dtype=np.int8).astype(np.float32)
        params[f"{name}_w"] = (quantized.reshape(shape) * scale).astype(np.float32)
    for name in ("conv1", "conv2", "conv3", "dense1", "dense2"):
        match = re.search(rf"    {name}: (\[[^\]]*\]),", source)
        if not match:
            raise SystemExit(f"Bias {name} not found in {path}")
        params[f"{name}_b"] = np.asarray(json.loads(match.group(1)), dtype=np.float32)
    return params, meta


class Formats:
    def __init__(self, path: Path) -> None:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        entries = []
        for country, spec in data["countries"].items():
            entries.append(
                {
                    "country": country,
                    "confidence": float(spec["confidence"]),
                    "priority": int(spec["priority"]),
                    "minLength": spec.get("minLength"),
                    "maxLength": spec.get("maxLength"),
                    "patterns": [re.compile(pattern) for pattern in spec["patterns"]],
                }
            )
        self.entries = sorted(
            entries, key=lambda item: (-item["confidence"], item["priority"], item["country"])
        )

    @classmethod
    def normalize(cls, text: str) -> str:
        if not text:
            return ""
        mapped = text.strip().upper().translate(
            str.maketrans("АВЕІКМНОРСТУХ", "ABEIKMHOPCTYX")
        )
        return re.sub(r"[^A-Z0-9]", "", mapped)

    def hypotheses(self, text: str) -> List[dict]:
        normalized = self.normalize(text)
        if not normalized:
            return []
        found = []
        for entry in self.entries:
            if entry["minLength"] is not None and len(normalized) < entry["minLength"]:
                continue
            if entry["maxLength"] is not None and len(normalized) > entry["maxLength"]:
                continue
            if any(pattern.search(normalized) for pattern in entry["patterns"]):
                found.append(
                    {
                        "country": entry["country"],
                        "confidence": entry["confidence"],
                        "priority": entry["priority"],
                    }
                )
        return found


def calibrate_probs(probs: np.ndarray, temperature: float) -> np.ndarray:
    if not np.isfinite(temperature) or abs(temperature - 1.0) < 1e-6:
        return probs
    exponent = 1.0 / max(0.25, temperature)
    powered = np.power(np.clip(probs, 1e-9, 1.0), exponent)
    return powered / powered.sum(axis=-1, keepdims=True)


VISUAL_CONFUSABLES = {
    "0": ["O"],
    "O": ["0"],
    "1": ["I", "7"],
    "I": ["1", "7"],
    "7": ["1", "I"],
    "2": ["Z"],
    "Z": ["2"],
    "5": ["S"],
    "S": ["5"],
    "6": ["G"],
    "G": ["6"],
    "8": ["B"],
    "B": ["8"],
    "T": ["7"],
    "X": ["K"],
    "K": ["X"],
}


def class_options(prob: np.ndarray) -> List[Tuple[str, float]]:
    ranked = sorted(
        ((CLASSES[index], float(prob[index])) for index in range(len(CLASSES))),
        key=lambda item: item[1],
        reverse=True,
    )
    chosen = [
        item
        for index, item in enumerate(ranked)
        if index == 0 or item[1] >= 0.045
    ][:4]
    if not chosen:
        return chosen
    by_char = {char: probability for char, probability in ranked}
    combined = dict(chosen)
    for char, probability in chosen[:2]:
        for confusable in VISUAL_CONFUSABLES.get(char, []):
            if confusable in combined:
                continue
            known = by_char.get(confusable, 0.0)
            combined[confusable] = min(probability, max(0.02, known))
    return sorted(combined.items(), key=lambda item: item[1], reverse=True)[:8]


def decode_sequence(
    probs: Sequence[np.ndarray],
    formats: Formats,
    temperature: float,
    beam_width: int = 48,
) -> dict:
    if not probs:
        return {"text": "", "country": None, "confidence": 0.0, "minConfidence": 0.0, "margin": 0.0, "hypotheses": []}
    options = [class_options(calibrate_probs(prob, temperature)) for prob in probs]
    raw_chars: List[str] = []
    raw_probs: List[float] = []
    raw_seconds: List[float] = []
    for opts in options:
        sorted_opts = sorted(opts, key=lambda item: item[1], reverse=True)
        raw_chars.append(sorted_opts[0][0])
        raw_probs.append(sorted_opts[0][1])
        raw_seconds.append(sorted_opts[1][1] if len(sorted_opts) > 1 else 0.0)
    raw_text = formats.normalize("".join(raw_chars))
    raw_conf = float(np.mean(raw_probs))
    raw_min = float(np.min(raw_probs))
    raw_margin = float(np.mean([max(0.0, p - s) for p, s in zip(raw_probs, raw_seconds)]))

    beams: List[Tuple[List[str], List[float], List[float], float]] = [([], [], [], 0.0)]
    for opts in options:
        second_best = opts[1][1] if len(opts) > 1 else 0.0
        next_beams = []
        for chars, probs_list, second_list, score in beams:
            for char, probability in opts:
                next_beams.append(
                    (
                        chars + [char],
                        probs_list + [probability],
                        second_list + [second_best],
                        score + float(np.log(max(1e-9, probability))),
                    )
                )
        next_beams.sort(key=lambda item: item[3], reverse=True)
        beams = next_beams[:beam_width]

    candidates: Dict[str, dict] = {}

    def evaluate(chars: List[str], probs_list: List[float], second_list: List[float], deleted: int) -> None:
        if len(chars) < 4:
            return
        text = formats.normalize("".join(chars))
        if not text:
            return
        hypotheses = formats.hypotheses(text)
        if not hypotheses:
            return
        count = len(probs_list)
        confidence = float(np.mean(probs_list))
        min_conf = float(np.min(probs_list))
        margin = float(np.mean([max(0.0, p - s) for p, s in zip(probs_list, second_list)]))
        avg_log = float(np.mean([np.log(max(1e-9, p)) for p in probs_list]))
        score = avg_log - deleted * 0.3 + hypotheses[0]["confidence"] * 0.02
        previous = candidates.get(text)
        if previous is not None and previous["score"] >= score:
            return
        candidates[text] = {
            "text": text,
            "country": hypotheses[0]["country"],
            "confidence": confidence,
            "minConfidence": min_conf,
            "margin": margin,
            "score": score,
        }

    for beam in beams:
        chars, probs_list, second_list, _ = beam
        evaluate(chars, probs_list, second_list, 0)
        for i in range(len(chars)):
            kept = [c for idx, c in enumerate(chars) if idx != i]
            kept_p = [p for idx, p in enumerate(probs_list) if idx != i]
            kept_s = [s for idx, s in enumerate(second_list) if idx != i]
            evaluate(kept, kept_p, kept_s, 1)
            for j in range(i + 1, len(chars)):
                kept2 = [c for idx, c in enumerate(chars) if idx not in (i, j)]
                kept2_p = [p for idx, p in enumerate(probs_list) if idx not in (i, j)]
                kept2_s = [s for idx, s in enumerate(second_list) if idx not in (i, j)]
                evaluate(kept2, kept2_p, kept2_s, 2)

    if not candidates:
        return {
            "text": raw_text,
            "country": None,
            "confidence": raw_conf,
            "minConfidence": raw_min,
            "margin": raw_margin,
            "hypotheses": [],
        }
    best = max(candidates.values(), key=lambda item: item["score"])
    hypotheses = formats.hypotheses(best["text"])
    best["hypotheses"] = hypotheses
    return best


def precision_recall_curve(
    results: Sequence[dict],
    min_avg_values: Sequence[float],
    min_char_values: Sequence[float],
    min_margin_values: Sequence[float],
) -> List[dict]:
    total = len(results)
    curve: List[dict] = []
    for min_avg in min_avg_values:
        for min_char in min_char_values:
            for min_margin in min_margin_values:
                accepted = 0
                correct = 0
                for item in results:
                    if not item["hypotheses"]:
                        continue
                    if (
                        item["confidence"] >= min_avg
                        and item["minConfidence"] >= min_char
                        and item["margin"] >= min_margin
                    ):
                        accepted += 1
                        if item["exact"]:
                            correct += 1
                if accepted == 0:
                    continue
                precision = correct / accepted
                recall = accepted / total if total else 0.0
                curve.append(
                    {
                        "minAvgConfidence": round(min_avg, 3),
                        "minCharConfidence": round(min_char, 3),
                        "minMargin": round(min_margin, 3),
                        "accepted": accepted,
                        "correctAccepted": correct,
                        "precision": round(precision, 4),
                        "recall": round(recall, 4),
                    }
                )
    # Keep the precision-recall frontier: for each accepted count only the
    # highest-precision threshold triple matters for choosing a guard.
    by_accepted: Dict[int, dict] = {}
    for point in curve:
        current = by_accepted.get(point["accepted"])
        if current is None or point["precision"] > current["precision"]:
            by_accepted[point["accepted"]] = point
    return sorted(
        by_accepted.values(),
        key=lambda item: (-item["accepted"], -item["precision"]),
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Calibrate OCR stable guard on validation glyph groups")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--formats", type=Path, default=DEFAULT_FORMATS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--val-percent", type=int, default=15)
    parser.add_argument("--target-precision", type=float, default=0.95)
    args = parser.parse_args(argv)

    data = np.load(args.dataset)
    if "plate_ids" not in data.files:
        raise SystemExit("Dataset has no plate_ids; rebuild charset with export_charset.py")
    x_all = data["x"].astype(np.float32).reshape(-1, IMAGE_SIZE, IMAGE_SIZE)
    y_all = data["y"].astype(np.int64)
    groups = data["groups"]
    plate_ids = data["plate_ids"]
    val_mask = salt_val_mask(groups, args.val_percent)
    x_val = x_all[val_mask]
    y_val = y_all[val_mask]
    val_plates = plate_ids[val_mask]
    if x_val.shape[0] == 0:
        raise SystemExit("Empty validation split")

    params, meta = parse_model_ts(args.model)
    model = Model(seed=0)
    model.params = params
    temperature = float(meta.get("temperature", 1.0))
    print(f"Running quantised model on {x_val.shape[0]} validation glyphs (T={temperature})...")
    probs = predict_probs(model, x_val[..., None], batch_size=256)
    formats = Formats(args.formats)

    # Reconstruct validation plate sequences from contiguous plate ids.
    starts = [0]
    for index in range(1, len(val_plates)):
        if val_plates[index] != val_plates[index - 1]:
            starts.append(index)
    starts.append(len(val_plates))

    results: List[dict] = []
    exact_count = 0
    valid_count = 0
    for start, end in zip(starts[:-1], starts[1:]):
        expected = "".join(CLASSES[int(label)] for label in y_val[start:end])
        decoded = decode_sequence(list(probs[start:end]), formats, temperature)
        exact = decoded["text"] == expected
        if exact:
            exact_count += 1
        if decoded["hypotheses"]:
            valid_count += 1
        decoded["exact"] = exact
        decoded["expected"] = expected
        results.append(decoded)

    total = len(results)
    avg_values = [0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.94]
    char_values = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
    margin_values = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
    curve = precision_recall_curve(results, avg_values, char_values, margin_values)
    eligible = [
        point
        for point in curve
        if point["precision"] >= args.target_precision and point["accepted"] > 0
    ]
    eligible.sort(key=lambda item: (-item["accepted"], -item["precision"]))
    chosen = eligible[0] if eligible else None
    current = {
        "minAvgConfidence": 0.5,
        "minCharConfidence": 0.3,
        "minMargin": 0.1,
    }
    current_stats = None
    accepted = [item for item in results if item["hypotheses"] and item["confidence"] >= current["minAvgConfidence"] and item["minConfidence"] >= current["minCharConfidence"] and item["margin"] >= current["minMargin"]]
    if accepted:
        current_stats = {
            **current,
            "accepted": len(accepted),
            "precision": round(sum(1 for item in accepted if item["exact"]) / len(accepted), 4),
            "recall": round(len(accepted) / total, 4),
        }
    summary = {
        "split": "validation",
        "valPercent": args.val_percent,
        "valGlyphs": int(x_val.shape[0]),
        "valPlates": total,
        "formatValidPlates": valid_count,
        "decoderExactPlates": exact_count,
        "decoderExactRate": round(exact_count / total, 4) if total else 0.0,
        "temperature": temperature,
        "targetPrecision": args.target_precision,
        "selectedThresholds": chosen,
        "currentThresholds": current_stats,
        "curve": curve,
        "allEligibleCount": len(eligible),
        "model": str(args.model),
    }
    write_json(args.out, summary)
    print(
        f"Validation plates: {total}, decoder exact: {exact_count} "
        f"({summary['decoderExactRate']:.1%}), format-valid: {valid_count}"
    )
    if chosen:
        print(
            f"Selected precision-first thresholds (precision >= {args.target_precision}): "
            f"avg>={chosen['minAvgConfidence']}, min>={chosen['minCharConfidence']}, "
            f"margin>={chosen['minMargin']} -> accepted {chosen['accepted']}, "
            f"precision {chosen['precision']}, recall {chosen['recall']}"
        )
    if current_stats:
        print(f"Current thresholds on val: {current_stats}")
    print(f"Calibration saved: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
