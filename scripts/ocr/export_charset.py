#!/usr/bin/env python3
"""Export normalized 32x32 character glyphs from the stage 0 train pool.

This is a dev-only tool. It uses the stage 0 train manifest (never the eval
corpus), segments characters with the same rules as the runtime ROI
preprocessor, and stores a compact train/val dataset keyed by plate group.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "bench"))

from common import CACHE_DIR, progress_bar, write_json  # noqa: E402

CLASSES = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
CHAR_TO_ID = {char: index for index, char in enumerate(CLASSES)}
GLYPH_SIZE = 32
DEFAULT_MANIFEST = CACHE_DIR / "corpus" / "v2" / "train" / "manifest.json"
DEFAULT_OUT = CACHE_DIR / "ocr" / "charset_v2.npz"


def group_bucket(group_key: str) -> int:
    digest = hashlib.sha256(f"val|{group_key}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100


def otsu_threshold(gray: np.ndarray) -> int:
    values = np.clip(gray, 0, 255).astype(np.uint8)
    hist = np.bincount(values.ravel(), minlength=256).astype(np.float64)
    total = float(values.size)
    sum_all = float(np.dot(np.arange(256), hist))
    weight_b = 0.0
    sum_b = 0.0
    best = -1.0
    threshold = 127
    for value in range(256):
        weight_b += hist[value]
        if weight_b == 0:
            continue
        weight_f = total - weight_b
        if weight_f == 0:
            break
        sum_b += value * hist[value]
        mean_b = sum_b / weight_b
        mean_f = (sum_all - sum_b) / weight_f
        variance = weight_b * weight_f * (mean_b - mean_f) ** 2
        if variance > best:
            best = variance
            threshold = value
    return threshold


def normalize_contrast(gray: np.ndarray) -> np.ndarray:
    low, high = np.percentile(gray, (2, 98))
    if high - low < 2:
        return gray.copy()
    return np.clip((gray - low) * (255.0 / (high - low)), 0, 255)


def polarize_light_background(gray: np.ndarray) -> np.ndarray:
    threshold = otsu_threshold(gray)
    h, w = gray.shape
    center = gray[int(h * 0.25) : int(h * 0.75) + 1, int(w * 0.25) : int(w * 0.75) + 1]
    light = int((center > threshold).sum())
    dark = center.size - light
    if light >= dark:
        return gray
    return 255.0 - gray


def adaptive_ink_mask(gray: np.ndarray, radius: int, offset: float) -> np.ndarray:
    h, w = gray.shape
    integral = np.zeros((h + 1, w + 1), dtype=np.float64)
    integral[1:, 1:] = gray.cumsum(axis=0).cumsum(axis=1)
    y0 = np.maximum(0, np.arange(h) - radius)
    y1 = np.minimum(h, np.arange(h) + radius + 1)
    x0 = np.maximum(0, np.arange(w) - radius)
    x1 = np.minimum(w, np.arange(w) + radius + 1)
    sums = (
        integral[y1[:, None], x1[None, :]]
        - integral[y0[:, None], x1[None, :]]
        - integral[y1[:, None], x0[None, :]]
        + integral[y0[:, None], x0[None, :]]
    )
    areas = (y1 - y0)[:, None] * (x1 - x0)[None, :]
    means = sums / np.maximum(areas, 1)
    return gray < (means - offset)


def strip_border_components(mask: np.ndarray) -> np.ndarray:
    """Remove ink components touching the image border (plate frame/divider)."""
    h, w = mask.shape
    result = mask.copy()
    if h == 0 or w == 0:
        return result
    seen = np.zeros((h, w), dtype=bool)
    queue: deque = deque()
    for x in range(w):
        for y in (0, h - 1):
            if result[y, x] and not seen[y, x]:
                seen[y, x] = True
                queue.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if result[y, x] and not seen[y, x]:
                seen[y, x] = True
                queue.append((y, x))
    while queue:
        y, x = queue.popleft()
        result[y, x] = False
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < h and 0 <= nx < w and result[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                queue.append((ny, nx))
    return result


def segment_characters(mask: np.ndarray) -> List[Tuple[int, int, int, int]]:
    h, w = mask.shape
    if h == 0 or w == 0:
        return []
    column_ink = mask.sum(axis=0)
    min_column_ink = max(2, round(h * 0.02))
    runs: List[Tuple[int, int]] = []
    start: Optional[int] = None
    for x in range(w + 1):
        active = x < w and column_ink[x] >= min_column_ink
        if active and start is None:
            start = x
        elif not active and start is not None:
            runs.append((start, x))
            start = None
    boxes: List[Tuple[int, int, int, int]] = []

    def add_box(x0: int, x1: int, top_limit: int) -> None:
        sub = mask[:top_limit, x0:x1]
        ys = np.where(sub.any(axis=1))[0]
        if ys.size == 0:
            return
        y0, y1 = int(ys[0]), int(ys[-1]) + 1
        width = x1 - x0
        height = y1 - y0
        aspect = width / max(1, height)
        if (
            height < h * 0.18
            or height > h * 0.98
            or width < max(2, h * 0.02)
            or aspect < 0.08
            or aspect > 1.6
        ):
            return
        boxes.append((x0, y0, width, height))

    for x0, x1 in runs:
        sub = mask[:, x0:x1]
        ys = np.where(sub.any(axis=1))[0]
        if ys.size == 0:
            continue
        y0, y1 = int(ys[0]), int(ys[-1]) + 1
        width = x1 - x0
        height = y1 - y0
        aspect = width / max(1, height)
        if aspect > 1.0 and width > max(8, h * 0.05):
            row_ink = mask[y0:y1, x0:x1].sum(axis=1)
            gap_threshold = max(1, round(width * 0.02))
            search_start = y0 + max(1, round(height * 0.35))
            search_end = y0 + max(1, round(height * 0.85))
            gap_rows = [
                row
                for row in range(search_start, min(search_end, y1 - 1))
                if row_ink[row - y0] <= gap_threshold
            ]
            top_limit = gap_rows[0] if gap_rows else None
            if top_limit is None and aspect > 1.6:
                top_limit = min(h, y0 + max(1, round(height * 0.78)))
            if top_limit is not None and top_limit > y0 + 4:
                band = mask[y0:top_limit, x0:x1]
                sub_cols = band.sum(axis=0)
                sub_min_ink = max(1, round((top_limit - y0) * 0.04))
                sub_runs: List[Tuple[int, int]] = []
                start: Optional[int] = None
                for index in range(len(sub_cols) + 1):
                    active = index < len(sub_cols) and sub_cols[index] >= sub_min_ink
                    if active and start is None:
                        start = index
                    elif not active and start is not None:
                        sub_runs.append((start + x0, index + x0))
                        start = None
                if len(sub_runs) > 1:
                    for sx0, sx1 in sub_runs:
                        add_box(sx0, sx1, top_limit)
                    continue
        add_box(x0, x1, h)
    return boxes


def select_significant_boxes(boxes: List[Tuple[int, int, int, int]]) -> List[Tuple[int, int, int, int]]:
    if len(boxes) < 4:
        return boxes
    max_height = max(box[3] for box in boxes)
    filtered = [box for box in boxes if box[3] >= max_height * 0.27]
    return filtered if len(filtered) >= 4 else boxes


def extract_boxes(gray: np.ndarray, expected_len: Optional[int] = None):
    h, w = gray.shape
    if h < 8 or w < 24:
        return None
    normalized = normalize_contrast(gray.astype(np.float32))
    polarized = polarize_light_background(normalized)
    radius = max(3, round(h * 0.075))
    masks = [
        adaptive_ink_mask(polarized, radius, 15.0),
        adaptive_ink_mask(polarized, max(3, round(h * 0.11)), 10.0),
        polarized <= otsu_threshold(polarized),
    ]
    fallback = None
    for raw_mask in masks:
        mask = strip_border_components(raw_mask)
        boxes = select_significant_boxes(segment_characters(mask))
        if expected_len is not None and len(boxes) == expected_len:
            return boxes, mask
        if fallback is None and len(boxes) >= 4:
            fallback = (boxes, mask)
    return fallback


def render_glyph(mask: np.ndarray, box: Tuple[int, int, int, int]) -> np.ndarray:
    x, y, width, height = box
    pixels = np.zeros((GLYPH_SIZE, GLYPH_SIZE), dtype=np.uint8)
    padding = 2
    available = GLYPH_SIZE - padding * 2
    scale = min(available / width, available / height)
    target_width = max(1, round(width * scale))
    target_height = max(1, round(height * scale))
    offset_x = (GLYPH_SIZE - target_width) // 2
    offset_y = (GLYPH_SIZE - target_height) // 2
    ys = np.minimum(height - 1, (np.arange(target_height) * height) // target_height)
    xs = np.minimum(width - 1, (np.arange(target_width) * width) // target_width)
    patch = mask[y + ys[:, None], x + xs[None, :]]
    pixels[offset_y : offset_y + target_height, offset_x : offset_x + target_width] = patch.astype(np.uint8)
    return pixels.ravel()


def select_entries(entries: Sequence[dict], max_plates: int, seed: int) -> List[dict]:
    """Select non-DE, non-label-suspect train plates (all by default)."""
    selected = [
        entry
        for entry in entries
        if entry.get("country") != "de"
        and "label-suspect" not in (entry.get("tags") or [])
    ]
    rng = random.Random(seed)
    rng.shuffle(selected)
    if max_plates and max_plates > 0:
        selected = selected[:max_plates]
    return selected


def process_batch(
    task: Tuple[str, int, List[dict]]
) -> Tuple[List[np.ndarray], List[int], List[int], List[str], List[int], int, int, int, List[int]]:
    cache_root_str, val_percent, batch = task
    cache_root = Path(cache_root_str)
    glyphs: List[np.ndarray] = []
    labels: List[int] = []
    splits: List[int] = []
    groups: List[str] = []
    plate_ids: List[int] = []
    counts = np.zeros(len(CLASSES), dtype=np.int64)
    plates_used = 0
    skipped_count = 0
    skipped_read = 0
    for entry in batch:
        image_path = cache_root / str(entry.get("image", ""))
        expected = str(entry.get("expected", ""))
        if not image_path.exists() or not expected:
            skipped_read += 1
            continue
        if any(char not in CHAR_TO_ID for char in expected):
            skipped_count += 1
            continue
        try:
            with Image.open(image_path) as image:
                gray = np.asarray(image.convert("L"), dtype=np.float32)
        except Exception:
            skipped_read += 1
            continue
        extracted = extract_boxes(gray, len(expected))
        if not extracted:
            skipped_count += 1
            continue
        boxes, mask = extracted
        if len(boxes) != len(expected):
            skipped_count += 1
            continue
        group_key = hashlib.sha256(
            f"{entry.get('source', '')}|{expected}".encode("utf-8")
        ).hexdigest()
        plate_key = hashlib.sha256(
            str(entry.get("id") or f"{entry.get('image', '')}|{expected}").encode("utf-8")
        ).hexdigest()
        plate_id = int(plate_key[:8], 16)
        split = 1 if group_bucket(group_key) < val_percent else 0
        for box, char in zip(boxes, expected):
            glyphs.append(render_glyph(mask, box))
            label = CHAR_TO_ID[char]
            labels.append(label)
            splits.append(split)
            groups.append(group_key)
            plate_ids.append(plate_id)
            counts[label] += 1
        plates_used += 1
    return glyphs, labels, splits, groups, plate_ids, plates_used, skipped_count, skipped_read, counts.tolist()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Export character glyph dataset from train pool v2")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--max-plates", type=int, default=0, help="0 = full non-DE train pool")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--val-percent", type=int, default=15)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    entries = select_entries(manifest.get("entries", []), args.max_plates, args.seed)
    print(
        f"Exporting glyphs from {len(entries)} train plates "
        f"(val {args.val_percent}% by plate group) -> {args.out}"
    )
    cache_root = args.manifest.parents[3]
    glyphs: List[np.ndarray] = []
    labels: List[int] = []
    splits: List[int] = []
    groups: List[str] = []
    plate_ids: List[int] = []
    plates_used = 0
    class_counts = np.zeros(len(CLASSES), dtype=np.int64)
    skipped_count = 0
    skipped_read = 0

    batches = [
        (str(cache_root), args.val_percent, entries[start_i : start_i + args.batch_size])
        for start_i in range(0, len(entries), max(1, args.batch_size))
    ]
    workers = max(1, min(args.workers, len(batches)))
    with progress_bar(len(entries), "export charset", unit="plate") as bar:
        if workers == 1:
            results = (process_batch(batch) for batch in batches)
            executor = None
        else:
            executor = ProcessPoolExecutor(max_workers=workers)
            results = executor.map(process_batch, batches)
        try:
            for batch, result in zip(batches, results):
                batch_glyphs, batch_labels, batch_splits, batch_groups, batch_plate_ids, used, skipped, skipped_read_batch, batch_counts = result
                glyphs.extend(batch_glyphs)
                labels.extend(batch_labels)
                splits.extend(batch_splits)
                groups.extend(batch_groups)
                plate_ids.extend(batch_plate_ids)
                plates_used += used
                skipped_count += skipped
                skipped_read += skipped_read_batch
                class_counts += np.asarray(batch_counts, dtype=np.int64)
                bar.update(len(batch[2]))
        finally:
            if executor is not None:
                executor.shutdown()

    if not glyphs:
        print("No glyphs exported; check manifest and segmentation.", file=sys.stderr)
        return 1
    x = np.stack(glyphs).astype(np.uint8)
    y = np.asarray(labels, dtype=np.uint8)
    split_array = np.asarray(splits, dtype=np.uint8)
    group_array = np.asarray(groups)
    plate_array = np.asarray(plate_ids, dtype=np.uint64)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = args.out.with_suffix(args.out.suffix + ".tmp.npz")
    np.savez_compressed(
        tmp_out,
        x=x,
        y=y,
        split=split_array,
        groups=group_array,
        plate_ids=plate_array,
    )
    tmp_out.replace(args.out)
    stats = {
        "classes": CLASSES,
        "glyphs": int(x.shape[0]),
        "platesUsed": plates_used,
        "platesSkippedCount": skipped_count,
        "platesSkippedRead": skipped_read,
        "platesSuccessRate": round(
            plates_used / max(1, plates_used + skipped_count + skipped_read), 4
        ),
        "trainGlyphs": int((split_array == 0).sum()),
        "valGlyphs": int((split_array == 1).sum()),
        "classCounts": {
            char: int(class_counts[index]) for index, char in enumerate(CLASSES)
        },
        "missingClasses": [
            char for index, char in enumerate(CLASSES) if class_counts[index] == 0
        ],
        "rareClasses": {
            char: int(class_counts[index])
            for index, char in enumerate(CLASSES)
            if 0 < class_counts[index] < 150
        },
        "manifest": str(args.manifest),
    }
    write_json(args.out.with_suffix(".stats.json"), stats)
    print(
        f"Exported {stats['glyphs']} glyphs from {plates_used} plates "
        f"(train {stats['trainGlyphs']}, val {stats['valGlyphs']}); "
        f"missing classes: {', '.join(stats['missingClasses']) or 'none'}"
    )
    print(f"Dataset: {args.out} ({args.out.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        raise SystemExit(130)
