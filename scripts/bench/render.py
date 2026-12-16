"""Deterministic ROI rendering and negative/background patch generation."""

from __future__ import annotations

import random
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PIL import Image, ImageStat


def _intersects(
    patch: Tuple[int, int, int, int],
    box: Tuple[float, float, float, float],
    padding: float = 0.0,
) -> bool:
    px, py, pw, ph = patch
    p_left, p_top, p_right, p_bottom = px, py, px + pw, py + ph
    bx1, by1, bx2, by2 = box
    pad_x = (bx2 - bx1) * padding
    pad_y = (by2 - by1) * padding
    b_left, b_top, b_right, b_bottom = bx1 - pad_x, by1 - pad_y, bx2 + pad_x, by2 + pad_y
    return not (
        p_right <= b_left
        or p_left >= b_right
        or p_bottom <= b_top
        or p_top >= b_bottom
    )


def _make_tqdm(total: int, desc: str, quiet: bool):
    from tqdm import tqdm

    return tqdm(
        total=total,
        desc=desc,
        unit="patch",
        disable=quiet or not sys.stderr.isatty(),
        dynamic_ncols=True,
        leave=True,
    )


def generate_detector_patches(
    detector_images: Sequence[Dict[str, Any]],
    count: int,
    seed: int,
    *,
    quiet: bool = False,
    desc: str = "detector patches",
    patch_aspect: float = 520.0 / 112.0,
    require_plate_free: bool = True,
) -> List[Dict[str, Any]]:
    """Cut deterministic plate-free patches from detector full frames.

    Every crop is checked against all annotated plate bboxes (with a small
    safety padding) so negatives cannot intersect a labeled number.
    """
    rng = random.Random(seed)
    order = list(detector_images)
    rng.shuffle(order)
    patches: List[Dict[str, Any]] = []
    used_images = 0

    with _make_tqdm(count, desc, quiet) as bar:
        for entry in order:
            if len(patches) >= count:
                break
            path = Path(entry["path"])
            boxes = [tuple(float(v) for v in box) for box in entry.get("boxes", [])]
            if require_plate_free and not boxes:
                # Keep annotations meaningful: only use frames that had labeled
                # plates so bbox avoidance can be verified.
                continue
            try:
                with Image.open(path) as source:
                    source.load()
                    image = source.convert("RGB")
            except Exception:
                continue
            used_images += 1
            width, height = image.size
            if width < 120 or height < 40:
                continue
            for _attempt in range(60):
                patch_width = int(width * rng.uniform(0.22, 0.55))
                patch_width = max(120, min(patch_width, width))
                patch_height = max(1, round(patch_width / patch_aspect))
                if patch_height > height:
                    patch_height = height
                    patch_width = max(1, round(patch_height * patch_aspect))
                if patch_width > width or patch_height > height:
                    continue
                x = rng.randint(0, width - patch_width)
                y = rng.randint(0, height - patch_height)
                rect = (x, y, patch_width, patch_height)
                if require_plate_free and any(
                    _intersects(rect, box, padding=0.08) for box in boxes
                ):
                    continue
                crop = image.crop((x, y, x + patch_width, y + patch_height))
                gray = crop.convert("L")
                if float(ImageStat.Stat(gray).stddev[0] or 0.0) < 8.0:
                    continue
                patches.append(
                    {
                        "image": crop,
                        "sourceFile": f"train/{entry['filename']}",
                        "crop": [x, y, patch_width, patch_height],
                        "sourceSize": [width, height],
                        "boxes": boxes,
                    }
                )
                bar.update(1)
                break

    if not quiet:
        print(
            f"{desc}: collected {len(patches)}/{count} patches "
            f"from {used_images} annotated frame(s)"
        )
    return patches


def _cover_resize(image: Image.Image, width: int, height: int) -> Image.Image:
    image = image.convert("RGB")
    ratio = max(width / image.width, height / image.height)
    resized = image.resize(
        (max(width, round(image.width * ratio)), max(height, round(image.height * ratio))),
        Image.Resampling.LANCZOS,
    )
    left = max(0, (resized.width - width) // 2)
    top = max(0, (resized.height - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def render_roi(
    plate_image: Image.Image,
    background_image: Image.Image,
    rng: random.Random,
    *,
    width: int = 520,
    height: int = 112,
    margin_min: float = 0.08,
    margin_max: float = 0.12,
    max_shift: float = 0.03,
) -> Image.Image:
    """Render a plate crop into a viewfinder-like 520:112 frame."""
    canvas = _cover_resize(background_image, width, height)
    plate = plate_image.convert("RGB")
    margin_x = rng.uniform(margin_min, margin_max)
    margin_y = rng.uniform(margin_min, margin_max)
    available_width = width * (1.0 - 2.0 * margin_x)
    available_height = height * (1.0 - 2.0 * margin_y)
    scale = min(available_width / plate.width, available_height / plate.height)
    scale *= rng.uniform(0.95, 1.0)
    target_width = max(1, round(plate.width * scale))
    target_height = max(1, round(plate.height * scale))
    resized = plate.resize((target_width, target_height), Image.Resampling.LANCZOS)
    shift_x = rng.uniform(-max_shift, max_shift) * width
    shift_y = rng.uniform(-max_shift, max_shift) * height
    x = round((width - target_width) / 2.0 + shift_x)
    y = round((height - target_height) / 2.0 + shift_y)
    x = max(0, min(width - target_width, x))
    y = max(0, min(height - target_height, y))
    canvas.paste(resized, (x, y))
    return canvas


def render_tilted_backgrounds(patches: Sequence[Dict[str, Any]]) -> List[Image.Image]:
    return [patch["image"] for patch in patches]


def save_png(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")
    image.save(path, format="PNG", optimize=False)
