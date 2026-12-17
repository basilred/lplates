"""Shared paths, configuration and deterministic hashing helpers."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Optional, TextIO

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


def human_bytes(value: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    amount = float(value)
    index = 0
    while amount >= 1024 and index < len(units) - 1:
        amount /= 1024.0
        index += 1
    return f"{amount:.1f} {units[index]}"


def _format_duration(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, remainder = divmod(int(seconds), 60)
    if minutes < 60:
        return f"{minutes}m{remainder:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


class ProgressBar:
    """tqdm-compatible progress bar that also reports progress in non-TTY output.

    In a TTY it delegates to tqdm (bytes/speed/ETA). When stderr is redirected or
    captured by an IDE/CI (non-TTY), it prints periodic progress lines with
    counts, percent, speed and ETA instead of staying silent. ``quiet=True``
    disables all output.
    """

    def __init__(
        self,
        total: Optional[int],
        desc: str,
        *,
        quiet: bool = False,
        unit: str = "it",
        unit_scale: bool = False,
        stream: Optional[TextIO] = None,
        min_interval: float = 1.0,
    ) -> None:
        self.total = total
        self.desc = desc
        self.quiet = quiet
        self.unit = unit
        self.unit_scale = unit_scale or unit == "B"
        self.stream = stream if stream is not None else sys.stderr
        self.min_interval = min_interval
        self.count = 0
        self.started = time.monotonic()
        self.last_emit = 0.0
        self._tqdm: Any = None
        self._closed = False

        if quiet:
            return
        if getattr(self.stream, "isatty", lambda: False)():
            try:
                from tqdm import tqdm

                self._tqdm = tqdm(
                    total=total,
                    desc=desc,
                    unit=unit,
                    unit_scale=self.unit_scale,
                    unit_divisor=1024,
                    disable=False,
                    dynamic_ncols=True,
                    leave=True,
                    file=self.stream,
                )
            except Exception:
                self._tqdm = None
        if self._tqdm is None:
            self._emit(final=False)

    def _format_amount(self, value: float) -> str:
        if self.unit == "B":
            return human_bytes(value)
        return f"{int(value):,}".replace(",", " ")

    def _emit(self, *, final: bool) -> None:
        if self.quiet or self._closed:
            return
        now = time.monotonic()
        elapsed = max(0.001, now - self.started)
        rate = self.count / elapsed
        if self.unit == "B":
            speed = f"{human_bytes(rate)}/s"
        else:
            speed = f"{rate:.1f} {self.unit}/s"
        percent = ""
        if self.total is not None:
            pct = 100.0 if self.total == 0 else (self.count / self.total) * 100.0
            percent = f" ({max(0.0, min(100.0, pct)):5.1f}%)"
            amount = f"{self._format_amount(self.count)}/{self._format_amount(self.total)}"
            if not final and self.count > 0 and rate > 0:
                eta = max(0.0, (self.total - self.count) / rate)
                tail = f" ETA {_format_duration(eta)}"
            elif final:
                tail = " done"
            else:
                tail = ""
        else:
            amount = self._format_amount(self.count)
            tail = " done" if final else ""
        line = (
            f"[{self.desc}] {amount}{percent} {speed}{tail} "
            f"elapsed {_format_duration(elapsed)}"
        )
        print(line, file=self.stream, flush=True)
        self.last_emit = now

    def update(self, amount: int = 1) -> None:
        self.count += amount
        if self.quiet:
            return
        if self._tqdm is not None:
            self._tqdm.update(amount)
            return
        if time.monotonic() - self.last_emit >= self.min_interval:
            self._emit(final=False)

    def close(self) -> None:
        if self._closed:
            return
        if self._tqdm is not None:
            self._tqdm.close()
        elif not self.quiet:
            self._emit(final=True)
        self._closed = True

    def __enter__(self) -> "ProgressBar":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        self.close()
        return False


def progress_bar(
    total: Optional[int],
    desc: str,
    *,
    quiet: bool = False,
    unit: str = "it",
    unit_scale: bool = False,
    stream: Optional[TextIO] = None,
    min_interval: float = 1.0,
) -> ProgressBar:
    return ProgressBar(
        total,
        desc,
        quiet=quiet,
        unit=unit,
        unit_scale=unit_scale,
        stream=stream,
        min_interval=min_interval,
    )


def iter_progress(
    iterable: Iterable[Any],
    *,
    desc: str,
    total: Optional[int] = None,
    unit: str = "it",
    quiet: bool = False,
    leave: bool = True,
) -> Iterator[Any]:
    """Wrap iterable with a TTY/non-TTY progress bar.

    ``leave`` is kept for backwards compatibility; completion always leaves the
    final summary line visible.
    """
    del leave
    with progress_bar(
        total, desc, quiet=quiet, unit=unit, unit_scale=unit == "B"
    ) as bar:
        for item in iterable:
            yield item
            bar.update(1)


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
