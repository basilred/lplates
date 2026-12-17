#!/usr/bin/env python3
"""Generate synthetic 32x32 character glyphs from system fonts + augmentations."""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path
from typing import List, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "bench"))
from common import CACHE_DIR, progress_bar, write_json  # noqa: E402

CLASSES = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GLYPH_SIZE = 32
DEFAULT_OUT = CACHE_DIR / "ocr" / "synthetic_v2.npz"


def find_fonts(max_fonts: int = 10) -> List[Path]:
    roots = [
        Path("/System/Library/Fonts"),
        Path("/System/Library/Fonts/Supplemental"),
        Path("/Library/Fonts"),
        Path("/usr/share/fonts"),
    ]
    preferred = ("arial", "helvetica", "times", "courier", "verdana", "georgia", "menlo", "tahoma")
    found: List[Path] = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if path.suffix.lower() not in {".ttf", ".ttc", ".otf"}:
                continue
            low = path.name.lower()
            if any(name in low for name in preferred) and low not in seen:
                seen.add(low)
                found.append(path)
            if len(found) >= max_fonts:
                return found
    # Fallback: any font files
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if path.suffix.lower() in {".ttf", ".ttc", ".otf"} and path.name.lower() not in seen:
                seen.add(path.name.lower())
                found.append(path)
                if len(found) >= max_fonts:
                    return found
    return found


def fit_glyph(mask: np.ndarray) -> np.ndarray:
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return np.zeros((GLYPH_SIZE, GLYPH_SIZE), dtype=np.uint8)
    crop = mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    height, width = crop.shape
    padding = 2
    available = GLYPH_SIZE - padding * 2
    scale = min(available / width, available / height)
    target_width = max(1, round(width * scale))
    target_height = max(1, round(height * scale))
    offset_x = (GLYPH_SIZE - target_width) // 2
    offset_y = (GLYPH_SIZE - target_height) // 2
    result = np.zeros((GLYPH_SIZE, GLYPH_SIZE), dtype=np.uint8)
    ys_idx = np.minimum(height - 1, (np.arange(target_height) * height) // target_height)
    xs_idx = np.minimum(width - 1, (np.arange(target_width) * width) // target_width)
    result[offset_y : offset_y + target_height, offset_x : offset_x + target_width] = crop[
        ys_idx[:, None], xs_idx[None, :]
    ]
    return result


def render_synthetic_char(char: str, fonts: List[Path], rng: random.Random) -> np.ndarray:
    font_path = fonts[rng.randrange(len(fonts))]
    size = rng.randint(42, 58)
    try:
        font = ImageFont.truetype(str(font_path), size=size)
    except Exception:
        font = ImageFont.load_default()
    canvas = Image.new("L", (64, 64), 255)
    draw = ImageDraw.Draw(canvas)
    bbox = draw.textbbox((0, 0), char, font=font)
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    x = (64 - width) // 2 - bbox[0] + rng.randint(-2, 2)
    y = (64 - height) // 2 - bbox[1] + rng.randint(-2, 2)
    draw.text((x, y), char, fill=0, font=font)
    angle = rng.uniform(-8.0, 8.0)
    if abs(angle) > 0.5:
        canvas = canvas.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
    arr = np.asarray(canvas)
    mask = arr < 128
    glyph = fit_glyph(mask)
    # Slight random dropout/noise to imitate real thresholding variation.
    if rng.random() < 0.35:
        ys, xs = np.where(glyph > 0)
        if len(ys) > 0:
            drop = rng.randint(0, max(1, len(ys) // 25))
            for _ in range(drop):
                idx = rng.randrange(len(ys))
                glyph[ys[idx], xs[idx]] = 0
    return glyph.ravel()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate synthetic glyphs for rare character classes")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--per-class", type=int, default=1400)
    parser.add_argument("--seed", type=int, default=42)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    fonts = find_fonts()
    if not fonts:
        raise SystemExit("No system fonts found for synthetic glyph generation")
    rng = random.Random(args.seed)
    total = args.per_class * len(CLASSES)
    x = np.zeros((total, GLYPH_SIZE * GLYPH_SIZE), dtype=np.uint8)
    y = np.zeros(total, dtype=np.uint8)
    index = 0
    print(f"Generating {total} synthetic glyphs from {len(fonts)} font(s): {[f.name for f in fonts]}")
    with progress_bar(total, "synthetic glyphs", unit="glyph") as bar:
        for class_index, char in enumerate(CLASSES):
            for _ in range(args.per_class):
                x[index] = render_synthetic_char(char, fonts, rng)
                y[index] = class_index
                index += 1
                bar.update(1)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.out, x=x, y=y)
    stats = {
        "classes": CLASSES,
        "perClass": args.per_class,
        "glyphs": int(total),
        "fonts": [str(f) for f in fonts],
        "out": str(args.out),
    }
    write_json(args.out.with_suffix(".stats.json"), stats)
    print(f"Synthetic dataset: {args.out} ({args.out.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        raise SystemExit(130)
