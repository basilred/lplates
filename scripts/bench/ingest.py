#!/usr/bin/env python3
"""Download, verify and unpack Nomeroff-Net source snapshots into the local cache.

The cache lives outside git (~/.cache/lplates-bench by default). Downloads show
progress in a TTY (tqdm bytes/speed/ETA), support HTTP Range resume via .part
files, check free disk space up front and record sha256+size in
bench/sources.lock (trust-on-first-use because upstream publishes no checksums).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from common import (
    ARCHIVES_DIR,
    BENCH_DIR,
    EXTRACTED_DIR,
    load_sources,
    select_sources,
    sha256_file,
    write_json,
)

LOCK_PATH = BENCH_DIR / "sources.lock"
CHUNK_SIZE = 1024 * 1024
RESERVE_GIB = 20.0
USER_AGENT = "lplates-bench/1.0 (+local benchmark ingest)"


class IngestError(RuntimeError):
    pass


class SnapshotChangedError(IngestError):
    pass


def _display(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{value} B"


def _make_bar(total: Optional[int], desc: str, quiet: bool):
    from tqdm import tqdm

    disable = quiet or not sys.stderr.isatty()
    return tqdm(
        total=total,
        desc=desc,
        unit="B",
        unit_scale=True,
        unit_divisor=1024,
        disable=disable,
        dynamic_ncols=True,
        leave=True,
    )


def load_lock() -> Dict[str, Any]:
    if not LOCK_PATH.exists():
        return {"schemaVersion": 1, "sources": {}}
    with LOCK_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    data.setdefault("schemaVersion", 1)
    data.setdefault("sources", {})
    return data


def save_lock(lock: Dict[str, Any], quiet: bool) -> None:
    write_json(LOCK_PATH, lock)
    if not quiet:
        print(f"lock updated: {LOCK_PATH.relative_to(BENCH_DIR.parent)}")


def head_size(url: str, timeout: int = 30) -> Optional[int]:
    request = urllib.request.Request(
        url, method="HEAD", headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            length = response.headers.get("Content-Length")
            return int(length) if length and length.isdigit() else None
    except Exception:
        return None


def parse_content_range_total(value: Optional[str]) -> Optional[int]:
    if not value or "/" not in value:
        return None
    total = value.rsplit("/", 1)[1].strip()
    if total.isdigit():
        return int(total)
    return None


def _verify_file(
    path: Path,
    expected_size: int,
    expected_sha: str,
    desc: str,
    quiet: bool,
) -> bool:
    actual_size = path.stat().st_size
    if actual_size != expected_size:
        return False
    actual_sha = sha256_file(path, progress=False)
    return actual_sha == expected_sha


def _hash_with_progress(path: Path, desc: str, quiet: bool) -> Tuple[int, str]:
    size = path.stat().st_size
    digest = __import__("hashlib").sha256()
    with _make_bar(size, desc, quiet) as bar, path.open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
            bar.update(len(chunk))
    return size, digest.hexdigest()


def download_source(
    dataset: Dict[str, Any],
    lock: Dict[str, Any],
    args: argparse.Namespace,
    index: int,
    count: int,
) -> None:
    source_id = dataset["id"]
    url = dataset["url"]
    filename = dataset["filename"]
    dest = ARCHIVES_DIR / filename
    part = ARCHIVES_DIR / (filename + ".part")
    locked = lock.get("sources", {}).get(source_id)
    expected_size = dataset.get("expectedSize")

    prefix = f"[{index}/{count}] {source_id}"
    if dest.exists():
        if locked:
            ok = _verify_file(
                dest,
                int(locked["size"]),
                str(locked["sha256"]),
                f"verify {source_id}",
                args.quiet,
            )
            if ok:
                if not args.quiet:
                    print(f"{prefix}: cached ({_display(dest.stat().st_size)})")
                return
            if not args.accept_new_snapshot:
                raise SnapshotChangedError(
                    f"{prefix}: cached archive does not match bench/sources.lock "
                    f"(expected {locked['size']} bytes sha256 {locked['sha256'][:12]}…, "
                    f"found {dest.stat().st_size} bytes). "
                    "This looks like a changed/corrupted snapshot. "
                    "Re-run with --accept-new-snapshot only if you intentionally "
                    "want to update the lock."
                )
            print(
                f"{prefix}: WARNING cached archive changed; "
                "--accept-new-snapshot given, updating lock",
                file=sys.stderr,
            )
        if not locked or args.accept_new_snapshot:
            size, digest = _hash_with_progress(dest, f"sha256 {source_id}", args.quiet)
            if expected_size and size != expected_size and not args.accept_new_snapshot:
                raise SnapshotChangedError(
                    f"{prefix}: downloaded/cached size {size} differs from "
                    f"expected {expected_size}. Re-run with --accept-new-snapshot "
                    "if upstream snapshot changed intentionally."
                )
            lock.setdefault("sources", {})[source_id] = {
                "url": url,
                "filename": filename,
                "size": size,
                "sha256": digest,
                "snapshot": dataset.get("snapshot"),
            }
            save_lock(lock, args.quiet)
            if not args.quiet:
                print(f"{prefix}: cached, recorded in lock ({_display(size)})")
            return

    if part.exists():
        part_size = part.stat().st_size
        if locked and part_size > int(locked["size"]):
            part.unlink()
            part_size = 0
    else:
        part_size = 0

    remote_size = head_size(url)
    total = int(locked["size"]) if locked else (remote_size or expected_size)
    if locked and remote_size is not None and remote_size != int(locked["size"]):
        if not args.accept_new_snapshot:
            raise SnapshotChangedError(
                f"{prefix}: upstream size {remote_size} differs from locked size "
                f"{locked['size']}. Re-run with --accept-new-snapshot to accept."
            )

    headers = {"User-Agent": USER_AGENT}
    if part_size > 0:
        headers["Range"] = f"bytes={part_size}-"
    request = urllib.request.Request(url, headers=headers)
    started = time.time()
    downloaded_now = 0
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            status = getattr(response, "status", 200)
            if part_size > 0 and status != 206:
                # Server ignored Range: restart from scratch.
                part_size = 0
                mode = "wb"
            else:
                mode = "ab" if part_size > 0 else "wb"
            if status == 206:
                content_total = parse_content_range_total(
                    response.headers.get("Content-Range")
                )
                if content_total:
                    total = content_total
            elif response.headers.get("Content-Length") and not total:
                total = int(response.headers["Content-Length"])

            bar_total = total
            with _make_bar(bar_total, prefix, args.quiet) as bar:
                if part_size:
                    bar.update(part_size)
                with part.open(mode) as output:
                    while True:
                        chunk = response.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        output.write(chunk)
                        downloaded_now += len(chunk)
                        bar.update(len(chunk))
    except urllib.error.HTTPError as error:
        if error.code == 416 and part.exists() and total and part.stat().st_size == total:
            pass
        else:
            raise IngestError(f"{prefix}: download failed: HTTP {error.code} {error.reason}") from error
    except Exception as error:
        raise IngestError(f"{prefix}: download failed: {error}") from error

    actual_size = part.stat().st_size
    if total is not None and actual_size != total:
        raise IngestError(
            f"{prefix}: incomplete download ({actual_size}/{total} bytes); "
            "partial file kept, re-run to resume"
        )
    if locked and actual_size != int(locked["size"]):
        if not args.accept_new_snapshot:
            raise SnapshotChangedError(
                f"{prefix}: snapshot size changed ({actual_size} vs locked "
                f"{locked['size']}). Re-run with --accept-new-snapshot to accept."
            )
    if expected_size and not locked and actual_size != int(expected_size):
        if not args.accept_new_snapshot:
            raise SnapshotChangedError(
                f"{prefix}: downloaded size {actual_size} differs from expected "
                f"{expected_size}. If upstream changed intentionally, use "
                "--accept-new-snapshot."
            )

    size, digest = _hash_with_progress(part, f"sha256 {source_id}", args.quiet)
    if locked:
        if size != int(locked["size"]) or digest != str(locked["sha256"]):
            if not args.accept_new_snapshot:
                raise SnapshotChangedError(
                    f"{prefix}: downloaded archive does not match lock sha256. "
                    "Re-run with --accept-new-snapshot to accept a new snapshot."
                )
            print(
                f"{prefix}: WARNING snapshot checksum differs; updating lock",
                file=sys.stderr,
            )
    elif expected_size and size != int(expected_size) and not args.accept_new_snapshot:
        raise SnapshotChangedError(
            f"{prefix}: checksum recorded for size {size}, expected {expected_size}"
        )

    part.replace(dest)
    lock.setdefault("sources", {})[source_id] = {
        "url": url,
        "filename": filename,
        "size": size,
        "sha256": digest,
        "snapshot": dataset.get("snapshot"),
    }
    save_lock(lock, args.quiet)
    if not args.quiet:
        elapsed = max(0.001, time.time() - started)
        rate = downloaded_now / elapsed
        print(
            f"{prefix}: downloaded {_display(size)} in {elapsed:.1f}s "
            f"({_display(rate)}/s), sha256 {digest[:12]}…"
        )


def _select_entries(
    role: str, zip_file: zipfile.ZipFile, source_id: str
) -> List[zipfile.ZipInfo]:
    selected: List[zipfile.ZipInfo] = []
    for info in zip_file.infolist():
        if info.is_dir():
            continue
        name = info.filename
        if role == "ocr":
            is_ann = "/ann/" in name and name.lower().endswith(".json")
            is_img = "/img/" in name and name.lower().rsplit(".", 1)[-1] in {
                "png",
                "jpg",
                "jpeg",
                "webp",
            }
            is_license = name.rsplit("/", 1)[-1].lower() in {"license.txt", "readme.txt"}
            if is_ann or is_img or is_license:
                selected.append(info)
        elif role == "detector":
            parts = name.split("/")
            if len(parts) >= 2 and parts[1] == "train" and (
                name.lower().endswith((".jpeg", ".jpg", ".png", ".json"))
            ):
                selected.append(info)
            elif name.rsplit("/", 1)[-1].lower() in {"license.txt", "readme.txt"}:
                selected.append(info)
        else:
            if name.rsplit("/", 1)[-1].lower() in {"license.txt", "readme.txt"}:
                selected.append(info)
    return selected


def _strip_top_dir(name: str) -> str:
    parts = name.split("/")
    if len(parts) > 1 and not name.endswith(".txt"):
        return "/".join(parts[1:])
    if len(parts) > 1 and name.endswith(".txt"):
        return parts[-1]
    return parts[-1]


def extract_source(dataset: Dict[str, Any], lock: Dict[str, Any], args: argparse.Namespace) -> None:
    source_id = dataset["id"]
    filename = dataset["filename"]
    archive = ARCHIVES_DIR / filename
    root = EXTRACTED_DIR / source_id
    marker = root / ".extracted.json"
    archive_meta = lock.get("sources", {}).get(source_id, {})
    expected_marker = {
        "archiveSha256": archive_meta.get("sha256"),
        "archiveSize": archive_meta.get("size"),
        "role": dataset.get("role"),
    }
    if marker.exists():
        try:
            current = json.loads(marker.read_text(encoding="utf-8"))
        except Exception:
            current = {}
        if all(current.get(key) == value for key, value in expected_marker.items()):
            if not args.quiet:
                print(f"    {source_id}: already extracted")
            return

    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zip_file:
        entries = _select_entries(str(dataset.get("role")), zip_file, source_id)
        total = len(entries)
        extracted = 0
        skipped = 0
        from tqdm import tqdm

        with tqdm(
            total=total,
            desc=f"extract {source_id}",
            unit="file",
            disable=args.quiet or not sys.stderr.isatty(),
            dynamic_ncols=True,
            leave=True,
        ) as bar:
            for info in entries:
                relative = _strip_top_dir(info.filename)
                target = (root / relative).resolve()
                try:
                    target.relative_to(root.resolve())
                except ValueError as error:
                    raise IngestError(f"Unsafe archive path: {info.filename}") from error
                bar.update(1)
                if target.exists() and target.stat().st_size == info.file_size:
                    skipped += 1
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = target.with_suffix(target.suffix + ".tmp")
                with zip_file.open(info) as source, temp.open("wb") as destination:
                    shutil.copyfileobj(source, destination, length=CHUNK_SIZE)
                temp.replace(target)
                extracted += 1
        marker_data = dict(expected_marker)
        marker_data.update({"entries": total, "extracted": extracted, "skipped": skipped})
        write_json(marker, marker_data)

    if not args.quiet:
        print(
            f"    {source_id}: extracted {extracted} files"
            + (f", skipped {skipped} cached" if skipped else "")
            + f" → {root}"
        )


def _needed_bytes(datasets: Iterable[Dict[str, Any]]) -> int:
    total = 0
    for dataset in datasets:
        dest = ARCHIVES_DIR / dataset["filename"]
        part = ARCHIVES_DIR / (dataset["filename"] + ".part")
        if dest.exists():
            continue
        expected = int(dataset.get("expectedSize") or 0)
        existing = part.stat().st_size if part.exists() else 0
        total += max(0, expected - existing)
    return total


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download and unpack Nomeroff-Net datasets into the local cache"
    )
    parser.add_argument(
        "--only",
        help="Comma-separated source ids/aliases (e.g. by,ru,ua,eu,detector)",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Process at most N selected sources"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print download/extract plan without touching the network or cache",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress progress/summary output")
    parser.add_argument(
        "--accept-new-snapshot",
        action="store_true",
        help="Allow updating bench/sources.lock when upstream snapshot changed",
    )
    parser.add_argument(
        "--reserve-gb",
        type=float,
        default=RESERVE_GIB,
        help="Minimum free disk space to keep in reserve, GB (default: 20)",
    )
    parser.add_argument(
        "--skip-extract",
        action="store_true",
        help="Download/verify archives only, do not unpack them",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    sources = load_sources()
    try:
        datasets = select_sources(sources, only=args.only, limit=args.limit)
    except SystemExit as error:
        print(str(error), file=sys.stderr)
        return 2
    if not datasets:
        print("No sources selected.", file=sys.stderr)
        return 2

    lock = load_lock()
    print(
        f"Benchmark cache: {ARCHIVES_DIR} "
        f"({len(datasets)} source(s), lock: {LOCK_PATH.name})"
    )
    if args.dry_run:
        for index, dataset in enumerate(datasets, start=1):
            dest = ARCHIVES_DIR / dataset["filename"]
            part = ARCHIVES_DIR / (dataset["filename"] + ".part")
            state = "cached" if dest.exists() else ("partial" if part.exists() else "download")
            locked = lock.get("sources", {}).get(dataset["id"])
            print(
                f"[{index}/{len(datasets)}] {dataset['id']}: {state}, "
                f"{_display(int(dataset.get('expectedSize') or 0))}, "
                f"lock={'yes' if locked else 'no'}, url={dataset['url']}"
            )
        print("Dry run: nothing downloaded or extracted.")
        return 0

    ARCHIVES_DIR.mkdir(parents=True, exist_ok=True)
    required = _needed_bytes(datasets)
    reserve = int(args.reserve_gb * 1024 * 1024 * 1024)
    free = shutil.disk_usage(ARCHIVES_DIR).free
    if free < required + reserve:
        print(
            "Not enough free disk space: "
            f"need {_display(required)} for downloads + {_display(reserve)} reserve, "
            f"available {_display(free)}. Free some space or set --reserve-gb.",
            file=sys.stderr,
        )
        return 3
    print(
        f"Disk check OK: need {_display(required)} + {_display(reserve)} reserve, "
        f"free {_display(free)}"
    )

    for index, dataset in enumerate(datasets, start=1):
        download_source(dataset, lock, args, index, len(datasets))
        if not args.skip_extract:
            extract_source(dataset, lock, args)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SnapshotChangedError as error:
        print(f"Snapshot error: {error}", file=sys.stderr)
        raise SystemExit(4)
    except IngestError as error:
        print(f"Ingest error: {error}", file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("\nInterrupted; partial .part and lock are kept.", file=sys.stderr)
        raise SystemExit(130)
