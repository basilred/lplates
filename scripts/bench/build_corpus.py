#!/usr/bin/env python3
"""Build the deterministic Stage 0 benchmark corpus from cached Nomeroff data.

Usage examples:
    python scripts/bench/build_corpus.py --split eval
    python scripts/bench/build_corpus.py --split train
    python scripts/bench/build_corpus.py --split all
    python scripts/bench/build_corpus.py --split eval --limit 10
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PIL import Image

from common import (
    BENCH_DIR,
    CACHE_DIR,
    CORPUS_ROOT,
    EXTRACTED_DIR,
    get_dotenv_bool,
    human_bytes,
    iter_progress,
    load_sources,
    load_yaml,
    manifest_sha256,
    sha256_text,
    write_json,
)
from nomeroff import load_detector_images, load_source_records, source_root
from quality import evaluate_image, evaluate_image_stats
from render import generate_detector_patches, render_roi, save_png
from selection import build_train_pool, select_eval_candidates

LOCK_PATH = BENCH_DIR / "sources.lock"
CORPUS_CONFIG_PATH = BENCH_DIR / "corpus.yaml"
COUNTRY_ORDER = ["ru", "ua", "de", "cz", "by", "negative"]


def _evaluate_record(task: Tuple[str, Dict[str, Any]]) -> Dict[str, Any]:
    root, record = task
    try:
        features = evaluate_image(Path(root) / record["relImage"], record.get("tags"))
    except Exception as error:  # keep the corpus build running on one bad file
        return dict(record, featureError=str(error))
    merged = dict(record)
    merged.update(features)
    return merged


def _source_archive_state(dataset: Dict[str, Any], lock: Dict[str, Any]) -> str:
    source_id = dataset["id"]
    archive = CACHE_DIR / "archives" / dataset["filename"]
    marker = EXTRACTED_DIR / source_id / ".extracted.json"
    if marker.exists():
        return "extracted"
    if archive.exists():
        return "downloaded"
    return "missing"


def _load_lock() -> Dict[str, Any]:
    if not LOCK_PATH.exists():
        return {"schemaVersion": 1, "sources": {}}
    try:
        return json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"schemaVersion": 1, "sources": {}}


def _ensure_extracted(dataset: Dict[str, Any]) -> None:
    root = source_root(dataset["id"])
    marker = root / ".extracted.json"
    if not marker.exists():
        raise SystemExit(
            f"Source {dataset['id']} is not extracted. "
            "Run: python scripts/bench/ingest.py"
        )


def _build_features(
    dataset: Dict[str, Any],
    records: List[Dict[str, Any]],
    *,
    quiet: bool,
    refresh: bool,
    workers: int,
) -> Tuple[List[Dict[str, Any]], int]:
    root = source_root(dataset["id"])
    features_path = root / "features.jsonl"
    meta_path = root / "features-meta.json"

    if not refresh and features_path.exists() and meta_path.exists():
        try:
            cached: List[Dict[str, Any]] = []
            with features_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        cached.append(json.loads(line))
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if (
                len(cached) == len(records)
                and meta.get("source") == dataset["id"]
                and meta.get("records") == len(records)
            ):
                valid = [item for item in cached if not item.get("featureError")]
                errors = len(cached) - len(valid)
                if not quiet:
                    print(
                        f"features {dataset['id']}: cached {len(valid)} valid"
                        + (f", {errors} unreadable" if errors else "")
                    )
                return valid, errors
        except Exception:
            pass

    tasks = [(str(root), record) for record in records]
    worker_count = max(1, min(workers, os.cpu_count() or 1, max(1, len(tasks))))
    if len(tasks) < 50:
        worker_count = 1

    evaluated: List[Dict[str, Any]]
    if worker_count == 1:
        iterator: Iterable[Dict[str, Any]] = (
            _evaluate_record(task) for task in tasks
        )
        evaluated = list(
            iter_progress(
                iterator,
                desc=f"quality {dataset['id']}",
                total=len(tasks),
                unit="img",
                quiet=quiet,
            )
        )
    else:
        with ProcessPoolExecutor(max_workers=worker_count) as executor:
            chunksize = max(1, min(32, len(tasks) // (worker_count * 8) or 1))
            iterator = executor.map(_evaluate_record, tasks, chunksize=chunksize)
            evaluated = list(
                iter_progress(
                    iterator,
                    desc=f"quality {dataset['id']}",
                    total=len(tasks),
                    unit="img",
                    quiet=quiet,
                )
            )

    valid = [item for item in evaluated if not item.get("featureError")]
    errors = len(evaluated) - len(valid)
    temp = features_path.with_suffix(".jsonl.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        for item in evaluated:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
    temp.replace(features_path)
    stats = {
        "source": dataset["id"],
        "records": len(records),
        "valid": len(valid),
        "unreadable": errors,
        "distribution": evaluate_image_stats(valid),
    }
    write_json(meta_path, stats)
    if not quiet:
        print(
            f"features {dataset['id']}: {len(valid)} valid"
            + (f", {errors} unreadable" if errors else "")
        )
    return valid, errors


def _entry_id(country: str, index: int) -> str:
    return f"{country}-{index:04d}"


def _counts_for_entries(entries: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    by_family: Dict[str, int] = {}
    by_country: Dict[str, int] = {}
    by_difficulty: Dict[str, int] = {}
    by_country_difficulty: Dict[str, Dict[str, int]] = {}
    for entry in entries:
        family = entry["family"]
        country = entry["country"]
        difficulty = entry["difficulty"]
        by_family[family] = by_family.get(family, 0) + 1
        by_country[country] = by_country.get(country, 0) + 1
        by_difficulty[difficulty] = by_difficulty.get(difficulty, 0) + 1
        nested = by_country_difficulty.setdefault(country, {})
        nested[difficulty] = nested.get(difficulty, 0) + 1
    return {
        "total": len(entries),
        "byFamily": dict(sorted(by_family.items())),
        "byCountry": dict(sorted(by_country.items())),
        "byDifficulty": dict(sorted(by_difficulty.items())),
        "byCountryDifficulty": {
            key: dict(sorted(value.items()))
            for key, value in sorted(by_country_difficulty.items())
        },
    }


def _write_sources_md(sources_cfg: Dict[str, Any], lock: Dict[str, Any], target: Path) -> None:
    license_info = sources_cfg.get("license", {})
    lines = [
        "# Dataset Sources & Attribution",
        "",
        "The Stage 0 benchmark corpus is derived from open AUTO.RIA / Nomeroff-Net",
        "datasets. The source images are downloaded into the local cache",
        "(`~/.cache/lplates-bench/`) and are **not redistributed** in this repository,",
        "in `dist/`, or in the PWA precache. Only metadata, manifests and reports are",
        "committed.",
        "",
        f"License: [{license_info.get('name', 'CC BY 4.0')}]({license_info.get('url', '')})",
        f"({license_info.get('id', 'CC-BY-4.0')}).",
        "",
        "| Source ID | Role | Snapshot | Archive | Size | SHA-256 | Attribution |",
        "|---|---|---|---|---|---|---|",
    ]
    lock_sources = lock.get("sources", {})
    for dataset in sources_cfg.get("datasets", []):
        source_id = dataset["id"]
        locked = lock_sources.get(source_id, {})
        size = locked.get("size", dataset.get("expectedSize"))
        size_text = human_bytes(int(size)) if size else "unknown"
        sha = locked.get("sha256", "not downloaded")
        lines.append(
            f"| `{source_id}` | {dataset.get('role')} | {dataset.get('snapshot')} | "
            f"`{dataset.get('filename')}` | {size_text} | `{sha}` | "
            f"{dataset.get('attribution')} |"
        )
    lines.extend(
        [
            "",
            "Upstream archive URLs are declared in `bench/sources.yaml`. Since the",
            "upstream does not publish checksums, `bench/sources.lock` records the",
            "sha256 and size on first download (trust-on-first-use); a changed snapshot",
            "requires an explicit `--accept-new-snapshot` in `scripts/bench/ingest.py`.",
            "",
            "License text: https://creativecommons.org/licenses/by/4.0/",
        ]
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _make_manifest_entry(
    candidate: Dict[str, Any],
    entry_id: str,
) -> Dict[str, Any]:
    return {
        "id": entry_id,
        "split": "eval",
        "family": candidate["family"],
        "country": candidate["country"],
        "expected": candidate["expected"],
        "negative": False,
        "difficulty": candidate["difficulty"],
        "tags": sorted(candidate.get("tags") or []),
        "source": candidate["source"],
        "sourceSplit": candidate.get("sourceSplit"),
        "sourceFile": candidate["relImage"],
        "tight": f"tight/{entry_id}.png",
        "roi": f"roi/{entry_id}.png",
        "phash": candidate["phash"],
        "width": candidate["width"],
        "height": candidate["height"],
        "blur": candidate["blur"],
        "contrast": candidate["contrast"],
        "tilt": candidate["tilt"],
    }


def _make_negative_entry(
    patch: Dict[str, Any],
    entry_id: str,
    detector_id: str,
) -> Dict[str, Any]:
    return {
        "id": entry_id,
        "split": "eval",
        "family": "negative",
        "country": "negative",
        "expected": "",
        "negative": True,
        "difficulty": "negative",
        "tags": ["negative"],
        "source": detector_id,
        "sourceSplit": "negative",
        "sourceFile": patch["sourceFile"],
        "crop": patch["crop"],
        "sourceSize": patch["sourceSize"],
        "tight": f"tight/{entry_id}.png",
        "roi": f"roi/{entry_id}.png",
    }


def _render_eval(
    corpus_dir: Path,
    positives: List[Dict[str, Any]],
    negatives: List[Dict[str, Any]],
    backgrounds: Sequence[Image.Image],
    roi_cfg: Dict[str, Any],
    seed: int,
    quiet: bool,
) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    tight_dir = corpus_dir / "tight"
    roi_dir = corpus_dir / "roi"
    tight_dir.mkdir(parents=True, exist_ok=True)
    roi_dir.mkdir(parents=True, exist_ok=True)

    counters: Dict[str, int] = {}
    ordered_positives = sorted(
        positives,
        key=lambda item: (
            COUNTRY_ORDER.index(item["country"])
            if item["country"] in COUNTRY_ORDER
            else 99,
            item["expected"],
            item["source"],
            item["relImage"],
        ),
    )
    iterator = iter_progress(
        ordered_positives,
        desc="render eval tight/roi",
        total=len(ordered_positives),
        unit="frame",
        quiet=quiet,
    )
    for candidate in iterator:
        counter = counters.get(candidate["country"], 0) + 1
        counters[candidate["country"]] = counter
        entry_id = _entry_id(candidate["country"], counter)
        original_path = source_root(candidate["source"]) / candidate["relImage"]
        with Image.open(original_path) as source:
            source.load()
            tight_image = source.convert("RGB")
        save_png(tight_image, tight_dir / f"{entry_id}.png")
        rng = random.Random(int(sha256_text(f"{seed}|{entry_id}")[:16], 16))
        background = backgrounds[rng.randrange(len(backgrounds))]
        roi_image = render_roi(
            tight_image,
            background,
            rng,
            width=int(roi_cfg.get("width", 520)),
            height=int(roi_cfg.get("height", 112)),
            margin_min=float(roi_cfg.get("marginMin", 0.08)),
            margin_max=float(roi_cfg.get("marginMax", 0.12)),
            max_shift=float(roi_cfg.get("maxShift", 0.03)),
        )
        save_png(roi_image, roi_dir / f"{entry_id}.png")
        entry = _make_manifest_entry(candidate, entry_id)
        entries.append(entry)

    ordered_negatives = sorted(
        negatives,
        key=lambda item: (item["sourceFile"], tuple(item["crop"])),
    )
    negative_iterator = iter_progress(
        ordered_negatives,
        desc="render eval negatives",
        total=len(ordered_negatives),
        unit="frame",
        quiet=quiet,
    )
    for index, patch in enumerate(negative_iterator, start=1):
        entry_id = _entry_id("neg", index)
        frame = patch["image"].convert("RGB").resize(
            (int(roi_cfg.get("width", 520)), int(roi_cfg.get("height", 112))),
            Image.Resampling.LANCZOS,
        )
        save_png(frame, tight_dir / f"{entry_id}.png")
        save_png(frame, roi_dir / f"{entry_id}.png")
        entries.append(_make_negative_entry(patch, entry_id, patch.get("detectorId", "")))
    return entries


def _train_manifest_entries(pool: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    entries = []
    for candidate in pool:
        digest = sha256_text(f"{candidate['source']}|{candidate['relImage']}")[:10]
        entries.append(
            {
                "id": f"tr-{digest}",
                "family": candidate["family"],
                "country": candidate["country"],
                "expected": candidate["expected"],
                "difficulty": candidate["difficulty"],
                "tags": sorted(candidate.get("tags") or []),
                "source": candidate["source"],
                "sourceSplit": candidate.get("sourceSplit"),
                "sourceFile": candidate["relImage"],
                # Relative to ~/.cache/lplates-bench (the cache root).
                "image": f"extracted/{candidate['source']}/{candidate['relImage']}",
                "phash": candidate["phash"],
                "width": candidate["width"],
                "height": candidate["height"],
            }
        )
    return entries


def _write_train_manifest(
    corpus_dir: Path,
    pool: Sequence[Dict[str, Any]],
    meta: Dict[str, Any],
    config: Dict[str, Any],
) -> Dict[str, Any]:
    train_dir = corpus_dir / "train"
    train_dir.mkdir(parents=True, exist_ok=True)
    entries = _train_manifest_entries(pool)
    by_country: Dict[str, int] = {}
    by_difficulty: Dict[str, int] = {}
    by_source: Dict[str, int] = {}
    for entry in entries:
        by_country[entry["country"]] = by_country.get(entry["country"], 0) + 1
        by_difficulty[entry["difficulty"]] = by_difficulty.get(entry["difficulty"], 0) + 1
        by_source[entry["source"]] = by_source.get(entry["source"], 0) + 1
    manifest = {
        "schemaVersion": 1,
        "corpusVersion": config.get("version", "v1"),
        "seed": int(config.get("seed", 42)),
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "splitRule": config.get("split", {}),
        "dedup": config.get("dedup", {}),
        "meta": meta,
        "counts": {
            "total": len(entries),
            "byCountry": dict(sorted(by_country.items())),
            "byDifficulty": dict(sorted(by_difficulty.items())),
            "bySource": dict(sorted(by_source.items())),
        },
        "imageRoot": "cache root (~/.cache/lplates-bench)",
        "entries": entries,
    }
    manifest["manifestSha256"] = manifest_sha256(manifest)
    write_json(train_dir / "manifest.json", manifest)
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build the deterministic Stage 0 LPR benchmark corpus"
    )
    parser.add_argument(
        "--split",
        choices=["eval", "train", "all"],
        default="eval",
        help="Which split to materialize (default: eval)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit eval manifest entries for quick smoke runs (not for baseline)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the corpus plan and cache status without writing anything",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress progress output")
    parser.add_argument(
        "--workers",
        type=int,
        default=min(8, os.cpu_count() or 1),
        help="Parallel workers for feature extraction (default: up to 8)",
    )
    parser.add_argument(
        "--refresh-features",
        action="store_true",
        help="Recompute cached image quality features and pHashes",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_yaml(CORPUS_CONFIG_PATH)
    sources_cfg = load_sources()
    lock = _load_lock()
    datasets = list(sources_cfg.get("datasets", []))
    version = str(config.get("version", "v1"))
    corpus_dir = CORPUS_ROOT / version
    seed = int(config.get("seed", 42))
    quotas = config.get("quotas", {})
    eval_percent = int(config.get("split", {}).get("evalGroupPercent", 25))
    families = config.get("countryFamilies", {})
    negative_quota = int(config.get("negativeQuota", 20))

    print(
        f"Corpus {version}: split={args.split}, seed={seed}, "
        f"evalGroups<{eval_percent}%, quotas={quotas}, negatives={negative_quota}"
    )
    print(f"Cache root: {CACHE_DIR}")

    ocr_datasets = [item for item in datasets if item.get("role") == "ocr"]
    detector_datasets = [item for item in datasets if item.get("role") == "detector"]
    detector = detector_datasets[0] if detector_datasets else None

    if args.dry_run:
        print("Plan:")
        for dataset in ocr_datasets:
            state = _source_archive_state(dataset, lock)
            features = (source_root(dataset["id"]) / "features.jsonl").exists()
            print(
                f"  OCR {dataset['id']}: {state}, "
                f"features={'cached' if features else 'to-compute'}, "
                f"allowed={dataset.get('allowedCountries')}"
            )
        if detector:
            state = _source_archive_state(detector, lock)
            print(f"  Detector {detector['id']}: {state} (negatives/backgrounds)")
        print(
            f"  Output: {corpus_dir}/manifest.json"
            + (" (train/manifest.json)" if args.split in {"train", "all"} else "")
        )
        print("Dry run: nothing downloaded, extracted, rendered or written.")
        return 0

    for dataset in ocr_datasets:
        _ensure_extracted(dataset)
    if args.split in {"eval", "all"} and detector:
        _ensure_extracted(detector)

    all_candidates: List[Dict[str, Any]] = []
    source_stats: Dict[str, Any] = {}
    feature_errors = 0
    for dataset in ocr_datasets:
        records, stats = load_source_records(dataset, quiet=args.quiet)
        features, errors = _build_features(
            dataset,
            records,
            quiet=args.quiet,
            refresh=args.refresh_features,
            workers=max(1, args.workers),
        )
        source_stats[dataset["id"]] = stats
        feature_errors += errors
        for item in features:
            item["family"] = families.get(item["country"], item["country"])
        all_candidates.extend(features)
        if not args.quiet:
            print(
                f"adapter {dataset['id']}: {stats['valid']}/{stats['annotations']} "
                f"valid records, {stats['invalidFormat']} invalid format, "
                f"{stats['labelSuspect']} label-suspect"
            )

    if not all_candidates:
        raise SystemExit("No valid OCR records found; check extracted sources.")

    selected, selection_warnings = select_eval_candidates(all_candidates, config)
    train_pool, train_meta = build_train_pool(all_candidates, selected, config)
    warnings = list(selection_warnings)

    # Verify no group leaks between the selected eval frames and the train pool.
    eval_groups = {
        sha256_text(f"{item['source']}|{item['expected']}") for item in selected
    }
    train_groups = {
        sha256_text(f"{item['source']}|{item['expected']}") for item in train_pool
    }
    if eval_groups & train_groups:
        raise AssertionError("Leakage guard failed: eval/train group overlap")

    corpus_dir.mkdir(parents=True, exist_ok=True)
    _write_sources_md(sources_cfg, lock, BENCH_DIR / "SOURCES.md")
    _write_sources_md(sources_cfg, lock, corpus_dir / "SOURCES.md")

    if args.split in {"eval", "all"}:
        if not detector:
            raise SystemExit("Detector dataset is required for eval negatives")
        detector_images = load_detector_images(detector, quiet=args.quiet)
        negatives = generate_detector_patches(
            detector_images,
            negative_quota,
            seed + 101,
            quiet=args.quiet,
            desc="negatives (detector)",
            require_plate_free=True,
        )
        backgrounds = generate_detector_patches(
            detector_images,
            int(config.get("backgroundBankSize", 48)),
            seed + 202,
            quiet=args.quiet,
            desc="roi backgrounds",
            require_plate_free=True,
        )
        for patch in negatives:
            patch["detectorId"] = detector["id"]
        if len(negatives) < negative_quota:
            warnings.append(
                f"negative: quota short by {negative_quota - len(negatives)} "
                f"(target {negative_quota}, got {len(negatives)})"
            )
        if not backgrounds:
            raise SystemExit("Could not generate ROI background patches from detector images")

        entries = _render_eval(
            corpus_dir,
            selected,
            negatives,
            [patch["image"] for patch in backgrounds],
            config.get("roi", {}),
            seed,
            args.quiet,
        )
        if args.limit is not None:
            if args.limit < 0:
                raise SystemExit("--limit must be >= 0")
            entries = entries[: args.limit]

        counts = _counts_for_entries(entries)
        cz_quota = int(quotas.get("cz", {}).get("total", 0))
        cz_count = int(counts.get("byCountry", {}).get("cz", 0))
        if cz_count < cz_quota:
            message = (
                f"cz: quota short by {cz_quota - cz_count} "
                f"(target {cz_quota}, selected {cz_count})"
            )
            if message not in warnings:
                warnings.append(message)
        negative_count = int(counts.get("byCountry", {}).get("negative", 0))
        if negative_count < negative_quota and args.limit is None:
            message = (
                f"negative: quota short by {negative_quota - negative_count} "
                f"(target {negative_quota}, selected {negative_count})"
            )
            if message not in warnings:
                warnings.append(message)

        locked_sources = lock.get("sources", {})
        manifest_sources = []
        for dataset in datasets:
            locked = locked_sources.get(dataset["id"], {})
            manifest_sources.append(
                {
                    "id": dataset["id"],
                    "role": dataset.get("role"),
                    "snapshot": dataset.get("snapshot"),
                    "url": dataset.get("url"),
                    "license": dataset.get("license"),
                    "attribution": dataset.get("attribution"),
                    "sha256": locked.get("sha256"),
                    "size": locked.get("size"),
                }
            )
        manifest = {
            "schemaVersion": 1,
            "corpusVersion": version,
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "seed": seed,
            "limit": args.limit,
            "splitRule": config.get("split", {}),
            "dedup": config.get("dedup", {}),
            "quotas": dict(quotas, negative=negative_quota),
            "roi": config.get("roi", {}),
            "sources": manifest_sources,
            "counts": counts,
            "warnings": sorted(set(warnings)),
            "trainPool": {
                "splitRule": config.get("split", {}),
                "dedup": config.get("dedup", {}),
                "manifest": "train/manifest.json",
                "recordCount": train_meta["count"],
                "groupCount": train_meta["groups"],
                "maxFramesPerPlate": train_meta["maxFramesPerPlate"],
                "phashHamming": train_meta["phashHamming"],
            },
            "entries": entries,
        }
        manifest["manifestSha256"] = manifest_sha256(manifest)
        write_json(corpus_dir / "manifest.json", manifest)
        print(
            f"eval corpus: {counts['total']} frames "
            f"→ {corpus_dir / 'manifest.json'} "
            f"(manifestSha256 {manifest['manifestSha256'][:12]}…)"
        )
        print(
            "  byFamily="
            + json.dumps(counts["byFamily"], ensure_ascii=False, sort_keys=True)
            + " byDifficulty="
            + json.dumps(counts["byDifficulty"], ensure_ascii=False, sort_keys=True)
        )
        if feature_errors:
            warnings.append(f"features: {feature_errors} unreadable image(s) skipped")
        if warnings:
            for warning in sorted(set(warnings)):
                print(f"WARNING: {warning}", file=sys.stderr)

    if args.split in {"train", "all"}:
        train_manifest = _write_train_manifest(corpus_dir, train_pool, train_meta, config)
        print(
            f"train pool: {train_meta['count']} records / {train_meta['groups']} groups "
            f"→ {corpus_dir / 'train' / 'manifest.json'} "
            f"(manifestSha256 {train_manifest['manifestSha256'][:12]}…)"
        )

    if not args.quiet:
        print(
            f"source records: {sum(stat['valid'] for stat in source_stats.values())} "
            f"valid across {len(ocr_datasets)} OCR dataset(s)"
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        raise SystemExit(130)
