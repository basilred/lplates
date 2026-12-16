"""Shared paths, configuration and deterministic hashing helpers."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Optional

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = REPO_ROOT / "bench"
CACHE_DIR = Path(
    os.environ.get("LPLATES_BENCH_CACHE", Path.home() / ".cache" / "lplates-bench")
).expanduser()
ARCHIVES_DIR = CACHE_DIR / "archives"
EXTRACTED_DIR = CACHE_DIR / "extracted"
CORPUS_ROOT = CACHE_DIR / "corpus"
LOG_DIR = CACHE_DIR / "logs"


def load_yaml(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Expected a mapping in {path}")
    return data


def load_sources() -> Dict[str, Any]:
    return load_yaml(BENCH_DIR / "sources.yaml")


def load_thresholds() -> Dict[str, Any]:
    path = BENCH_DIR / "thresholds.yaml"
    if not path.exists():
        return {}
    return load_yaml(path)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path, chunk_size: int = 1024 * 1024, progress: bool = False) -> str:
    digest = hashlib.sha256()
    total = path.stat().st_size
    iterator: Iterable[bytes]
    with path.open("rb") as handle:
        if progress:
            iterator = iter_progress(
                iter(lambda: handle.read(chunk_size), b""),
                desc=f"sha256 {path.name}",
                total=total,
                unit="B",
            )
        else:
            iterator = iter(lambda: handle.read(chunk_size), b"")
        for chunk in iterator:
            digest.update(chunk)
    return digest.hexdigest()


def manifest_sha256(manifest: Dict[str, Any]) -> str:
    """Hash only stable, comparable manifest content (no timestamp/hash fields)."""
    payload = {
        key: value
        for key, value in manifest.items()
        if key not in {"manifestSha256", "createdAt"}
    }
    return sha256_text(canonical_json(payload))


def write_json(path: Path, value: Any, *, canonical: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if canonical:
        text = canonical_json(value)
    else:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")


def iter_progress(
    iterable: Iterable[Any],
    *,
    desc: str,
    total: Optional[int] = None,
    unit: str = "it",
    quiet: bool = False,
    leave: bool = True,
) -> Iterator[Any]:
    """Wrap iterable with tqdm, automatically disabled for non-TTY output."""
    show = not quiet and sys.stderr.isatty()
    if not show:
        yield from iterable
        return
    from tqdm import tqdm

    yield from tqdm(
        iterable,
        desc=desc,
        total=total,
        unit=unit,
        unit_scale=unit == "B",
        unit_divisor=1024,
        leave=leave,
        dynamic_ncols=True,
    )


def human_bytes(value: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    amount = float(value)
    index = 0
    while amount >= 1024 and index < len(units) - 1:
        amount /= 1024.0
        index += 1
    return f"{amount:.1f} {units[index]}"


def git_info() -> Dict[str, Any]:
    commit = "unknown"
    dirty = False
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip()
        status = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True
        )
        dirty = bool(status.strip())
    except Exception:
        pass
    return {"gitCommit": commit, "gitDirty": dirty}


def get_dotenv_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def select_sources(
    sources_cfg: Dict[str, Any],
    only: Optional[str] = None,
    limit: Optional[int] = None,
) -> list:
    datasets = list(sources_cfg.get("datasets", []))
    if only:
        tokens = {token.strip().lower() for token in only.split(",") if token.strip()}
        selected = []
        for item in datasets:
            aliases = {
                str(item.get("id", "")).lower(),
                str(item.get("country", "")).lower(),
                str(item.get("role", "")).lower(),
                str(item.get("filename", "")).lower(),
            }
            aliases.update(str(alias).lower() for alias in item.get("aliases", []))
            if tokens & aliases:
                selected.append(item)
        known = ", ".join(item["id"] for item in datasets)
        unknown = tokens - {
            alias
            for item in datasets
            for alias in (
                [str(item.get("id", "")).lower(), str(item.get("country", "")).lower(),
                 str(item.get("role", "")).lower()]
                + [str(a).lower() for a in item.get("aliases", [])]
            )
        }
        if unknown:
            raise SystemExit(f"Unknown source selector(s): {', '.join(sorted(unknown))}. Known: {known}")
        datasets = selected
    if limit is not None:
        if limit < 0:
            raise SystemExit("--limit must be >= 0")
        datasets = datasets[:limit]
    return datasets
