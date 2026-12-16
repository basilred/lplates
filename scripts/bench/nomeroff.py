"""Adapters for AUTO.RIA / Nomeroff-Net OCR and detector archives."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

from common import EXTRACTED_DIR, write_json
from formats import get_registry
from normalize import normalize_plate

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")


def source_root(source_id: str) -> Path:
    return EXTRACTED_DIR / source_id


def _make_tqdm(total: int, desc: str, quiet: bool):
    from tqdm import tqdm

    return tqdm(
        total=total,
        desc=desc,
        unit="file",
        disable=quiet or not sys.stderr.isatty(),
        dynamic_ncols=True,
        leave=True,
    )


def _image_index(root: Path) -> Dict[str, Path]:
    index: Dict[str, Path] = {}
    for split_dir in sorted(root.iterdir()) if root.exists() else []:
        if not split_dir.is_dir():
            continue
        img_dir = split_dir / "img"
        if not img_dir.is_dir():
            continue
        for entry in sorted(img_dir.iterdir()):
            if not entry.is_file():
                continue
            stem = entry.name.rsplit(".", 1)[0]
            key = f"{split_dir.name}/{stem}"
            index.setdefault(key, entry)
    return index


def parse_ocr_records(
    dataset: Dict[str, Any],
    root: Optional[Path] = None,
    *,
    quiet: bool = False,
) -> tuple:
    """Parse Nomeroff OCR annotations into normalized, format-valid records.

    Returns (records, stats). This function never touches the network.
    """
    source_id = dataset["id"]
    root = root or source_root(source_id)
    registry = get_registry()
    allowed = list(dataset.get("allowedCountries") or [dataset.get("country", "")])
    allowed = [country for country in allowed if country]
    image_index = _image_index(root)

    annotation_files: List[Path] = []
    for split_dir in sorted(root.iterdir()) if root.exists() else []:
        if not split_dir.is_dir():
            continue
        ann_dir = split_dir / "ann"
        if ann_dir.is_dir():
            annotation_files.extend(
                path for path in sorted(ann_dir.iterdir()) if path.suffix.lower() == ".json"
            )

    records: List[Dict[str, Any]] = []
    stats: Dict[str, Any] = {
        "source": source_id,
        "annotations": len(annotation_files),
        "matchedImages": 0,
        "valid": 0,
        "missingImage": 0,
        "emptyLabel": 0,
        "invalidFormat": 0,
        "parseError": 0,
        "labelSuspect": 0,
        "byCountry": {},
        "bySplit": {},
    }

    with _make_tqdm(len(annotation_files), f"parse {source_id}", quiet) as bar:
        for ann_path in annotation_files:
            bar.update(1)
            split = ann_path.parent.parent.name
            stem = ann_path.stem
            image = image_index.get(f"{split}/{stem}")
            try:
                annotation = json.loads(ann_path.read_text(encoding="utf-8"))
            except Exception:
                stats["parseError"] += 1
                continue
            if not image:
                stats["missingImage"] += 1
                continue
            stats["matchedImages"] += 1
            raw_label = annotation.get("description", "")
            normalized = normalize_plate(raw_label)
            if not normalized:
                stats["emptyLabel"] += 1
                continue
            hypothesis = registry.classify(normalized, allowed=allowed or None)
            if not hypothesis:
                stats["invalidFormat"] += 1
                continue
            country = hypothesis["country"]
            tags: List[str] = []
            predicted = (annotation.get("moderation") or {}).get("predicted")
            if predicted:
                normalized_predicted = normalize_plate(str(predicted))
                if normalized_predicted and normalized_predicted != normalized:
                    tags.append("label-suspect")
                    stats["labelSuspect"] += 1
            record = {
                "source": source_id,
                "sourceCountry": dataset.get("country"),
                "country": country,
                "expected": normalized,
                "rawLabel": raw_label,
                "sourceSplit": split,
                "relImage": str(image.relative_to(root)),
                "relAnnotation": str(ann_path.relative_to(root)),
                "tags": tags,
                "annotationSize": annotation.get("size"),
            }
            records.append(record)
            stats["valid"] += 1
            stats["byCountry"][country] = stats["byCountry"].get(country, 0) + 1
            stats["bySplit"][split] = stats["bySplit"].get(split, 0) + 1

    records.sort(key=lambda item: (item["sourceSplit"], item["relImage"]))
    return records, stats


def load_source_records(
    dataset: Dict[str, Any],
    *,
    quiet: bool = False,
    refresh: bool = False,
) -> tuple:
    """Load cached OCR records (records.jsonl + record-stats.json)."""
    root = source_root(dataset["id"])
    records_path = root / "records.jsonl"
    stats_path = root / "record-stats.json"
    if not refresh and records_path.exists() and stats_path.exists():
        records: List[Dict[str, Any]] = []
        with records_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
        return records, stats

    records, stats = parse_ocr_records(dataset, root, quiet=quiet)
    temp = records_path.with_suffix(".jsonl.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    temp.replace(records_path)
    write_json(stats_path, stats)
    return records, stats


def _bbox_from_region(region: Dict[str, Any]) -> Optional[List[float]]:
    shape = region.get("shape_attributes") or {}
    name = shape.get("name")
    if name == "polygon":
        xs = shape.get("all_points_x") or []
        ys = shape.get("all_points_y") or []
        if xs and ys and len(xs) == len(ys):
            return [float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))]
    if "x" in shape and "y" in shape and "width" in shape and "height" in shape:
        x, y = float(shape["x"]), float(shape["y"])
        width, height = float(shape["width"]), float(shape["height"])
        return [x, y, x + width, y + height]
    if "cx" in shape and "cy" in shape and "rx" in shape and "ry" in shape:
        cx, cy = float(shape["cx"]), float(shape["cy"])
        rx, ry = float(shape["rx"]), float(shape["ry"])
        return [cx - rx, cy - ry, cx + rx, cy + ry]
    if "cx" in shape and "cy" in shape and "r" in shape:
        cx, cy, radius = float(shape["cx"]), float(shape["cy"]), float(shape["r"])
        return [cx - radius, cy - radius, cx + radius, cy + radius]
    return None


def load_detector_images(
    dataset: Dict[str, Any],
    *,
    quiet: bool = False,
) -> List[Dict[str, Any]]:
    """Parse VIA detector annotations and return image paths with plate bboxes."""
    source_id = dataset["id"]
    root = source_root(source_id)
    train_dir = root / "train"
    if not train_dir.is_dir():
        raise FileNotFoundError(f"Detector train directory is missing: {train_dir}")

    merged: Dict[str, Dict[str, Any]] = {}
    for json_path in sorted(train_dir.glob("*.json")):
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        metadata = payload.get("_via_img_metadata")
        if not isinstance(metadata, dict):
            continue
        for filename, info in metadata.items():
            actual_name = info.get("filename") or filename
            entry = merged.setdefault(
                actual_name, {"filename": actual_name, "boxes": []}
            )
            for region in info.get("regions") or []:
                bbox = _bbox_from_region(region)
                if not bbox:
                    continue
                duplicate = any(
                    all(abs(a - b) <= 1e-6 for a, b in zip(existing, bbox))
                    for existing in entry["boxes"]
                )
                if not duplicate:
                    entry["boxes"].append(bbox)

    images: List[Dict[str, Any]] = []
    for name in sorted(merged):
        image_path = train_dir / name
        if not image_path.exists():
            # Some VIA keys include a path prefix.
            image_path = train_dir / Path(name).name
        if not image_path.exists():
            continue
        images.append(
            {
                "filename": Path(name).name,
                "path": image_path,
                "boxes": merged[name]["boxes"],
            }
        )
    if not quiet:
        print(f"detector annotations: {len(images)} images with boxes")
    return images
