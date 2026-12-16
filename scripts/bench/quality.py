"""Image quality features, difficulty tags and perceptual hashing.

Uses Pillow only (no numpy/OpenCV) so the benchmark remains a lightweight
dev-only Python tool.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from PIL import Image, ImageFilter, ImageStat

# Thresholds are intentionally centralized for calibration against the corpus.
THRESHOLDS = {
    "blur_hard": 18.0,
    "blur_medium": 55.0,
    "contrast_hard": 18.0,
    "contrast_medium": 32.0,
    "tilt_hard": 8.0,
    "tilt_medium": 3.0,
    "width_hard": 48,
    "height_hard": 12,
    "width_medium": 85,
    "height_medium": 21,
    "aspect_min": 1.7,
    "aspect_max": 7.0,
}

_ANALYSIS_WIDTH = 96
_TILT_WIDTH = 64

_COS_TABLE = [
    [
        math.cos(math.pi * (2 * position + 1) * frequency / 32.0)
        for position in range(16)
    ]
    for frequency in range(8)
]


def _prepare_gray(image: Image.Image, width: int) -> Image.Image:
    gray = image.convert("L")
    if gray.width <= width:
        return gray
    height = max(1, round(gray.height * width / gray.width))
    return gray.resize((width, height), Image.Resampling.LANCZOS)


def blur_score(gray: Image.Image) -> float:
    """Variance of Laplacian on a normalized grayscale image."""
    small = _prepare_gray(gray, _ANALYSIS_WIDTH)
    if small.width < 3 or small.height < 3:
        return 0.0
    kernel = ImageFilter.Kernel(
        (3, 3),
        (0, 1, 0, 1, -4, 1, 0, 1, 0),
        scale=1,
        offset=128,
    )
    laplacian = small.filter(kernel)
    stat = ImageStat.Stat(laplacian)
    variance = float(stat.var[0]) if stat.var else 0.0
    return round(variance, 2)


def contrast_score(gray: Image.Image) -> float:
    small = _prepare_gray(gray, _ANALYSIS_WIDTH)
    stat = ImageStat.Stat(small)
    stddev = float(stat.stddev[0]) if stat.stddev else 0.0
    return round(stddev, 2)


def tilt_score(gray: Image.Image) -> float:
    """Estimate dominant edge deviation from horizontal/vertical, in degrees."""
    small = _prepare_gray(gray, _TILT_WIDTH)
    if small.width < 4 or small.height < 4:
        return 0.0
    width, height = small.size
    pixels = list(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else list(small.getdata())
    cos_sum = 0.0
    sin_sum = 0.0
    for y in range(1, height - 1):
        row = y * width
        above = row - width
        below = row + width
        for x in range(1, width - 1):
            left = pixels[row + x - 1]
            right = pixels[row + x + 1]
            up = pixels[above + x]
            down = pixels[below + x]
            gx = right - left
            gy = down - up
            magnitude = math.hypot(gx, gy)
            if magnitude < 8.0:
                continue
            angle = math.atan2(gy, gx)
            weight = magnitude * magnitude
            cos_sum += weight * math.cos(2.0 * angle)
            sin_sum += weight * math.sin(2.0 * angle)
    if cos_sum == 0.0 and sin_sum == 0.0:
        return 0.0
    angle = 0.5 * math.atan2(sin_sum, cos_sum)
    degrees = math.degrees(angle)
    degrees = ((degrees + 45.0) % 90.0) - 45.0
    return round(abs(degrees), 2)


def phash(image: Image.Image) -> str:
    """64-bit pHash (DCT-based, 16x16 -> 8x8 low frequencies), as 16 hex chars."""
    gray = image.convert("L").resize((16, 16), Image.Resampling.LANCZOS)
    pixels = list(gray.get_flattened_data()) if hasattr(gray, "get_flattened_data") else list(gray.getdata())
    grid = [pixels[row * 16 : (row + 1) * 16] for row in range(16)]

    # Separable DCT: horizontal 8 coefficients per row, then vertical 8 per col.
    horizontal = [[0.0] * 8 for _ in range(16)]
    for y in range(16):
        row = grid[y]
        out = horizontal[y]
        for u in range(8):
            cos_row = _COS_TABLE[u]
            total = 0.0
            for x in range(16):
                total += row[x] * cos_row[x]
            out[u] = total

    coefficients: List[float] = []
    for v in range(8):
        cos_col = _COS_TABLE[v]
        for u in range(8):
            if u == 0 and v == 0:
                continue
            total = 0.0
            for y in range(16):
                total += horizontal[y][u] * cos_col[y]
            coefficients.append(total)

    ordered = sorted(coefficients)
    middle = len(ordered) // 2
    median = (
        ordered[middle]
        if len(ordered) % 2 == 1
        else (ordered[middle - 1] + ordered[middle]) / 2.0
    )
    bits = 0
    for coefficient in coefficients:
        bits = (bits << 1) | (1 if coefficient > median else 0)
    return f"{bits:016x}"


def phash_distance(first: str, second: str) -> int:
    return bin(int(first, 16) ^ int(second, 16)).count("1")


def _difficulty_from_features(
    width: int,
    height: int,
    blur: float,
    contrast: float,
    tilt: float,
    tags: Iterable[str],
) -> tuple:
    tag_set = set(tags)
    hard_reasons: List[str] = []
    medium_reasons: List[str] = []
    aspect = width / height if height else 0.0

    if blur < THRESHOLDS["blur_hard"]:
        hard_reasons.append("blurry")
    elif blur < THRESHOLDS["blur_medium"]:
        medium_reasons.append("soft-focus")

    if contrast < THRESHOLDS["contrast_hard"]:
        hard_reasons.append("low-contrast")
    elif contrast < THRESHOLDS["contrast_medium"]:
        medium_reasons.append("muted-contrast")

    if tilt > THRESHOLDS["tilt_hard"]:
        hard_reasons.append("tilted")
    elif tilt > THRESHOLDS["tilt_medium"]:
        medium_reasons.append("slight-tilt")

    if (
        width < THRESHOLDS["width_hard"]
        or height < THRESHOLDS["height_hard"]
        or aspect < THRESHOLDS["aspect_min"]
        or aspect > THRESHOLDS["aspect_max"]
    ):
        hard_reasons.append("small-or-odd-crop")
    elif width < THRESHOLDS["width_medium"] or height < THRESHOLDS["height_medium"]:
        medium_reasons.append("small-crop")

    if "label-suspect" in tag_set:
        medium_reasons.append("label-suspect")

    all_tags = sorted(set(hard_reasons + medium_reasons + list(tag_set)))
    if hard_reasons:
        difficulty = "hard"
    elif medium_reasons:
        difficulty = "medium"
    else:
        difficulty = "clean"
    return difficulty, all_tags


def evaluate_image(path: Path, extra_tags: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """Compute quality features, pHash and difficulty tags for one plate crop."""
    with Image.open(path) as image:
        image.load()
        width, height = image.size
        gray = image.convert("L")
        blur = blur_score(gray)
        contrast = contrast_score(gray)
        tilt = tilt_score(gray)
        perceptual_hash = phash(image)
    difficulty, tags = _difficulty_from_features(
        width, height, blur, contrast, tilt, extra_tags or []
    )
    return {
        "width": width,
        "height": height,
        "aspect": round(width / height, 3) if height else 0.0,
        "blur": blur,
        "contrast": contrast,
        "tilt": tilt,
        "phash": perceptual_hash,
        "difficulty": difficulty,
        "tags": tags,
    }


def evaluate_image_stats(features: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize feature distributions (useful for threshold calibration)."""
    items = list(features)
    if not items:
        return {}
    summary: Dict[str, Any] = {"count": len(items)}
    for key in ("blur", "contrast", "tilt", "width", "height"):
        values = sorted(float(item[key]) for item in items)
        summary[key] = {
            "min": values[0],
            "p10": values[int(0.1 * (len(values) - 1))],
            "p50": values[len(values) // 2],
            "p90": values[int(0.9 * (len(values) - 1))],
            "max": values[-1],
        }
    for key in ("difficulty",):
        counts: Dict[str, int] = {}
        for item in items:
            counts[item[key]] = counts.get(item[key], 0) + 1
        summary[key] = counts
    return summary
