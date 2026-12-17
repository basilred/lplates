#!/usr/bin/env python3
"""Compute, save, compare and gate Stage 0 LPR benchmark metrics.

Examples:
    python scripts/bench/metrics.py --predictions bench/results/raw/predictions.jsonl \\
        --label baseline --stage 0 --save
    python scripts/bench/metrics.py --compare bench/results/BASELINE.json \\
        --with bench/results/runs/<new>.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from common import (
    BENCH_DIR,
    CORPUS_ROOT,
    REPO_ROOT,
    git_info,
    load_thresholds,
    load_yaml,
    manifest_sha256,
)
from formats import get_registry
from normalize import normalize_plate

DEFAULT_THRESHOLDS_PATH = BENCH_DIR / "thresholds.yaml"
DEFAULT_REPORT_DIR = BENCH_DIR / "results" / "v2"
COUNTRY_ORDER = ["ru", "ua", "cz", "by", "negative"]


def levenshtein(first: str, second: str) -> int:
    if first == second:
        return 0
    if not first:
        return len(second)
    if not second:
        return len(first)
    previous = list(range(len(second) + 1))
    for row_index, char_first in enumerate(first, start=1):
        current = [row_index]
        for column_index, char_second in enumerate(second, start=1):
            insert_cost = current[column_index - 1] + 1
            delete_cost = previous[column_index] + 1
            replace_cost = previous[column_index - 1] + (
                0 if char_first == char_second else 1
            )
            current.append(min(insert_cost, delete_cost, replace_cost))
        previous = current
    return previous[-1]


def percentile(values: Sequence[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * quantile
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _load_predictions(path: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    predictions: Dict[str, Dict[str, Any]] = {}
    lines = 0
    duplicates = 0
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            lines += 1
            item = json.loads(line)
            item_id = str(item.get("id", ""))
            if not item_id:
                continue
            if item_id in predictions:
                duplicates += 1
            predictions[item_id] = item
    return predictions, {"lines": lines, "duplicates": duplicates, "unique": len(predictions)}


def _load_manifest(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _metrics_for_group(
    entries: Sequence[Dict[str, Any]],
    predictions: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    positives = [entry for entry in entries if not entry.get("negative")]
    negatives = [entry for entry in entries if entry.get("negative")]

    exact_hits = 0
    edit_total = 0
    reference_chars = 0
    top1_hits = 0
    top3_hits = 0
    latencies: List[float] = []
    frames: List[float] = []
    stable_positives = 0
    exact_stable = 0
    glyph_matches = 0
    registry = get_registry()

    for entry in positives:
        expected = normalize_plate(entry.get("expected", ""))
        prediction = predictions.get(entry["id"], {})
        got = normalize_plate(str(prediction.get("got", "")))
        if got == expected:
            exact_hits += 1
        glyph_count = prediction.get("glyphCount")
        if glyph_count is not None and int(glyph_count) == len(expected):
            glyph_matches += 1
        edit_total += levenshtein(got, expected)
        reference_chars += len(expected)
        predicted_hypotheses = prediction.get("countryHypotheses")
        if isinstance(predicted_hypotheses, list) and predicted_hypotheses:
            hypotheses = [str(country) for country in predicted_hypotheses]
        elif prediction.get("predictedCountry"):
            hypotheses = [str(prediction.get("predictedCountry"))]
        else:
            hypotheses = [item["country"] for item in registry.hypotheses(got)]
        expected_country = entry.get("country")
        if hypotheses:
            if hypotheses[0] == expected_country:
                top1_hits += 1
            if expected_country in hypotheses[:3]:
                top3_hits += 1
        if prediction.get("stable"):
            stable_positives += 1
            if got == expected:
                exact_stable += 1
        if prediction.get("stable") and prediction.get("ms") is not None:
            try:
                latencies.append(float(prediction["ms"]))
            except (TypeError, ValueError):
                pass
        if prediction.get("stable") and prediction.get("frames") is not None:
            try:
                frames.append(float(prediction["frames"]))
            except (TypeError, ValueError):
                pass

    false_stable = 0
    for entry in negatives:
        prediction = predictions.get(entry["id"], {})
        if prediction.get("stable"):
            false_stable += 1

    positive_count = len(positives)
    negative_count = len(negatives)
    return {
        "count": len(entries),
        "positiveCount": positive_count,
        "negativeCount": negative_count,
        "exactMatch": round(exact_hits / positive_count, 6) if positive_count else 0.0,
        "cer": round(edit_total / reference_chars, 6) if reference_chars else 0.0,
        "countryTop1": round(top1_hits / positive_count, 6) if positive_count else 0.0,
        "countryTop3": round(top3_hits / positive_count, 6) if positive_count else 0.0,
        "falseStable": round(false_stable / negative_count, 6) if negative_count else 0.0,
        "falseStableCount": false_stable,
        "stableCount": stable_positives,
        "exactStableCount": exact_stable,
        "stablePrecision": round(exact_stable / stable_positives, 6) if stable_positives else 0.0,
        "wrongStableCount": stable_positives - exact_stable,
        "wrongStableRate": round(
            (stable_positives - exact_stable) / positive_count, 6
        ) if positive_count else 0.0,
        "glyphCountMatchRate": round(glyph_matches / positive_count, 6) if positive_count else 0.0,
        "latencyP50": round(percentile(latencies, 0.5), 3) if latencies else 0.0,
        "latencyP95": round(percentile(latencies, 0.95), 3) if latencies else 0.0,
    }


def _group_by(
    entries: Sequence[Dict[str, Any]], key: str
) -> Dict[str, List[Dict[str, Any]]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for entry in entries:
        value = str(entry.get(key, "unknown"))
        grouped.setdefault(value, []).append(entry)
    return dict(sorted(grouped.items()))


def _failures(
    entries: Sequence[Dict[str, Any]],
    predictions: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    registry = get_registry()
    failures: List[Dict[str, Any]] = []
    for entry in entries:
        prediction = predictions.get(entry["id"], {})
        got_raw = str(prediction.get("got", ""))
        got = normalize_plate(got_raw)
        if entry.get("negative"):
            if prediction.get("stable"):
                failures.append(
                    {
                        "id": entry["id"],
                        "expected": "",
                        "got": got,
                        "country": "negative",
                        "family": "negative",
                        "difficulty": entry.get("difficulty"),
                        "category": "false-stable",
                        "stable": True,
                        "timeout": bool(prediction.get("timedOut")),
                    }
                )
            continue
        expected = normalize_plate(entry.get("expected", ""))
        exact = got == expected
        predicted_hypotheses = prediction.get("countryHypotheses")
        if isinstance(predicted_hypotheses, list) and predicted_hypotheses:
            hypotheses = [str(country) for country in predicted_hypotheses]
        elif prediction.get("predictedCountry"):
            hypotheses = [str(prediction.get("predictedCountry"))]
        else:
            hypotheses = [item["country"] for item in registry.hypotheses(got)]
        country_ok = bool(hypotheses and hypotheses[0] == entry.get("country"))
        if exact and country_ok:
            continue
        category = "exact-mismatch"
        if not prediction:
            category = "missing-prediction"
        elif not got:
            category = "empty-result"
        elif not country_ok:
            category = "country-mismatch"
        failures.append(
            {
                "id": entry["id"],
                "expected": expected,
                "got": got,
                "gotRaw": got_raw,
                "country": entry.get("country"),
                "family": entry.get("family"),
                "difficulty": entry.get("difficulty"),
                "category": category,
                "stable": bool(prediction.get("stable")),
                "timeout": bool(prediction.get("timedOut")),
                "predictedCountry": prediction.get("predictedCountry"),
                "countryHypotheses": prediction.get("countryHypotheses") or [],
                "cer": round(
                    levenshtein(got, expected) / max(1, len(expected)), 6
                ),
            }
        )
    return failures


def compute_report(
    manifest: Dict[str, Any],
    predictions: Dict[str, Dict[str, Any]],
    *,
    manifest_path: Optional[Path] = None,
    predictions_meta: Optional[Dict[str, Any]] = None,
    prediction_stats: Optional[Dict[str, Any]] = None,
    label: str = "run",
    stage: int = 0,
    pipeline_id: str = "opencv+tesseract",
    pipeline_version: str = "unknown",
    model: str = "tesseract.js-eng",
) -> Dict[str, Any]:
    entries = list(manifest.get("entries", []))
    entries_by_id = {entry["id"]: entry for entry in entries}
    missing = [entry_id for entry_id in entries_by_id if entry_id not in predictions]
    extra = [entry_id for entry_id in predictions if entry_id not in entries_by_id]
    augmented = dict(predictions)
    for entry_id in missing:
        augmented[entry_id] = {
            "id": entry_id,
            "got": "",
            "stable": False,
            "missing": True,
            "timedOut": True,
        }

    aggregate_group = _metrics_for_group(entries, augmented)
    by_country = {
        key: _metrics_for_group(group, augmented)
        for key, group in _group_by(entries, "country").items()
    }
    by_family = {
        key: _metrics_for_group(group, augmented)
        for key, group in _group_by(entries, "family").items()
    }
    by_difficulty = {
        key: _metrics_for_group(group, augmented)
        for key, group in _group_by(entries, "difficulty").items()
    }

    positives = [entry for entry in entries if not entry.get("negative")]
    latencies: List[float] = []
    frames: List[float] = []
    for entry in positives:
        prediction = augmented.get(entry["id"], {})
        if not prediction.get("stable"):
            continue
        if prediction.get("ms") is not None:
            try:
                latencies.append(float(prediction["ms"]))
            except (TypeError, ValueError):
                pass
        if prediction.get("frames") is not None:
            try:
                frames.append(float(prediction["frames"]))
            except (TypeError, ValueError):
                pass

    timestamp = datetime.now(timezone.utc)
    iso = timestamp.isoformat()
    commit = git_info().get("gitCommit", "unknown")
    run_id = f"{timestamp.strftime('%Y-%m-%dT%H-%M-%SZ')}__{label}__{commit}"
    node_version = "unknown"
    try:
        node_version = subprocess.check_output(
            ["node", "--version"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        pass
    environment = {
        "gitCommit": commit,
        "gitDirty": bool(git_info().get("gitDirty")),
        "browser": (predictions_meta or {}).get("browser", "unknown"),
        "os": platform.platform(),
        "python": platform.python_version(),
        "node": node_version,
    }
    if predictions_meta:
        environment["benchMeta"] = predictions_meta

    aggregated = dict(aggregate_group)
    aggregated.pop("latencyP50", None)
    aggregated.pop("latencyP95", None)
    aggregated.update(
        {
            "exactMatch": aggregate_group["exactMatch"],
            "cer": aggregate_group["cer"],
            "countryTop1": aggregate_group["countryTop1"],
            "countryTop3": aggregate_group["countryTop3"],
            "falseStable": aggregate_group["falseStable"],
            "positiveCount": aggregate_group["positiveCount"],
            "negativeCount": aggregate_group["negativeCount"],
        }
    )
    report = {
        "schemaVersion": 1,
        "run": {
            "id": run_id,
            "label": label,
            "stage": int(stage),
            "timestamp": iso,
            "predictionCount": len(predictions),
            "missingPredictions": len(missing),
            "extraPredictions": len(extra),
            "duplicatePredictions": int((prediction_stats or {}).get("duplicates", 0)),
        },
        "environment": environment,
        "corpus": {
            "manifestSha256": manifest.get("manifestSha256")
            or manifest_sha256(manifest),
            "manifestPath": manifest_path.name if manifest_path else "manifest.json",
            "corpusVersion": manifest.get("corpusVersion"),
            "seed": manifest.get("seed"),
            "counts": manifest.get("counts", {}),
        },
        "pipeline": {
            "id": pipeline_id,
            "version": pipeline_version,
            "model": model,
            "device": "chromium-playwright",
        },
        "metrics": {
            "aggregate": aggregated,
            "byCountry": by_country,
            "byFamily": by_family,
            "byDifficulty": by_difficulty,
            "latency": {
                "p50": round(percentile(latencies, 0.5), 3) if latencies else 0.0,
                "p95": round(percentile(latencies, 0.95), 3) if latencies else 0.0,
                "samples": len(latencies),
            },
            "framesToStable": {
                "p50": round(percentile(frames, 0.5), 3) if frames else 0.0,
                "p95": round(percentile(frames, 0.95), 3) if frames else 0.0,
                "samples": len(frames),
            },
        },
        "failures": _failures(entries, augmented),
    }
    return report


def _fmt_fraction(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return f"{float(value) * 100.0:.1f}%"


def _fmt_ms(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return f"{float(value):.0f} ms"


def _fmt_count(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return f"{int(round(float(value)))}"


def _fmt_frames(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return f"{float(value):.1f} кадр."


def _compare_row(
    label: str,
    old: Optional[float],
    new: Optional[float],
    formatter,
    *,
    lower_is_better: bool = False,
    delta_kind: Optional[str] = None,
) -> str:
    old_text = formatter(old)
    new_text = formatter(new)
    if old is None or new is None:
        delta = "n/a"
    else:
        delta_value = float(new) - float(old)
        kind = delta_kind or (
            "fraction" if formatter is _fmt_fraction
            else "frames" if formatter is _fmt_frames
            else "count" if formatter is _fmt_count
            else "ms"
        )
        if kind == "fraction":
            delta = f"{delta_value * 100.0:+.1f} п.п."
        elif kind == "frames":
            delta = f"{delta_value:+.1f} кадр."
        elif kind == "count":
            delta = f"{delta_value:+.0f}"
        else:
            delta = f"{delta_value:+.0f} ms"
    marker = ""
    if old is not None and new is not None and new != old:
        improved = new < old if lower_is_better else new > old
        marker = " ✔" if improved else " ✘"
    return f"| {label} | {old_text} | {new_text} | {delta}{marker} |"


def compare_reports(old: Dict[str, Any], new: Dict[str, Any]) -> Tuple[str, bool]:
    old_sha = old.get("corpus", {}).get("manifestSha256")
    new_sha = new.get("corpus", {}).get("manifestSha256")
    valid = bool(old_sha and new_sha and old_sha == new_sha)
    lines = [
        "| Метрика | OLD | NEW | Δ |",
        "|---|---:|---:|---:|",
    ]
    old_metrics = old.get("metrics", {})
    new_metrics = new.get("metrics", {})
    old_agg = old_metrics.get("aggregate", {})
    new_agg = new_metrics.get("aggregate", {})
    old_label = old.get("run", {}).get("label", "old")
    new_label = new.get("run", {}).get("label", "new")
    lines[0] = f"| Метрика | {old_label} | {new_label} | Δ |"
    lines.append(
        _compare_row(
            "Exact-match (all)",
            old_agg.get("exactMatch"),
            new_agg.get("exactMatch"),
            _fmt_fraction,
        )
    )
    for country in COUNTRY_ORDER:
        if country == "negative":
            continue
        old_country = old_metrics.get("byCountry", {}).get(country)
        new_country = new_metrics.get("byCountry", {}).get(country)
        if old_country or new_country:
            lines.append(
                _compare_row(
                    f"Exact-match {country.upper()}",
                    (old_country or {}).get("exactMatch"),
                    (new_country or {}).get("exactMatch"),
                    _fmt_fraction,
                )
            )
    lines.append(
        _compare_row(
            "CER (lower is better)",
            old_agg.get("cer"),
            new_agg.get("cer"),
            _fmt_fraction,
            lower_is_better=True,
        )
    )
    lines.append(
        _compare_row(
            "Country top-1",
            old_agg.get("countryTop1"),
            new_agg.get("countryTop1"),
            _fmt_fraction,
        )
    )
    lines.append(
        _compare_row(
            "Country top-3",
            old_agg.get("countryTop3"),
            new_agg.get("countryTop3"),
            _fmt_fraction,
        )
    )
    lines.append(
        _compare_row(
            "False-stable (lower is better)",
            old_agg.get("falseStable"),
            new_agg.get("falseStable"),
            _fmt_fraction,
            lower_is_better=True,
        )
    )
    lines.append(
        _compare_row(
            "Stable precision",
            old_agg.get("stablePrecision"),
            new_agg.get("stablePrecision"),
            _fmt_fraction,
        )
    )
    lines.append(
        _compare_row(
            "Wrong-stable positives (lower is better)",
            old_agg.get("wrongStableCount"),
            new_agg.get("wrongStableCount"),
            _fmt_count,
            lower_is_better=True,
        )
    )
    lines.append(
        _compare_row(
            "Glyph count match rate",
            old_agg.get("glyphCountMatchRate"),
            new_agg.get("glyphCountMatchRate"),
            _fmt_fraction,
        )
    )
    old_latency = old_metrics.get("latency", {})
    new_latency = new_metrics.get("latency", {})
    lines.append(
        _compare_row(
            "Latency p50 (ms)",
            old_latency.get("p50"),
            new_latency.get("p50"),
            _fmt_ms,
            lower_is_better=True,
        )
    )
    lines.append(
        _compare_row(
            "Latency p95 (ms)",
            old_latency.get("p95"),
            new_latency.get("p95"),
            _fmt_ms,
            lower_is_better=True,
        )
    )
    old_frames = old_metrics.get("framesToStable", {})
    new_frames = new_metrics.get("framesToStable", {})
    lines.append(
        _compare_row(
            "Frames-to-stable p50",
            old_frames.get("p50"),
            new_frames.get("p50"),
            _fmt_frames,
            lower_is_better=True,
        )
    )
    lines.append(
        _compare_row(
            "Frames-to-stable p95",
            old_frames.get("p95"),
            new_frames.get("p95"),
            _fmt_frames,
            lower_is_better=True,
        )
    )
    iana = "valid"
    if not valid:
        iana = "INVALID (manifestSha256 differs — corpus changed)"
    old_samples = int(old_latency.get("samples") or 0)
    new_samples = int(new_latency.get("samples") or 0)
    notes: List[str] = []
    if old_samples and new_samples and max(old_samples, new_samples) > 2 * min(old_samples, new_samples):
        notes.append(
            f"WARNING: latency sample sizes differ (OLD {old_samples}, NEW {new_samples}); "
            "latency comparison is not apples-to-apples."
        )
    lines.extend(
        [
            "",
            f"Comparison {iana}.",
            f"OLD manifestSha256: {old_sha}",
            f"NEW manifestSha256: {new_sha}",
            *notes,
        ]
    )
    return "\n".join(lines), valid


def evaluate_thresholds(
    report: Dict[str, Any], thresholds: Dict[str, Any]
) -> List[str]:
    rules = thresholds.get("thresholds", thresholds)
    metrics = report.get("metrics", {})
    aggregate = metrics.get("aggregate", {})
    latency = metrics.get("latency", {})
    frames = metrics.get("framesToStable", {})
    violations: List[str] = []

    minimum_map = {
        "minExactMatch": aggregate.get("exactMatch"),
        "minCountryTop1": aggregate.get("countryTop1"),
        "minCountryTop3": aggregate.get("countryTop3"),
        "minStablePrecision": aggregate.get("stablePrecision"),
        "minGlyphCountMatchRate": aggregate.get("glyphCountMatchRate"),
    }
    for key, actual in minimum_map.items():
        if key in rules and rules[key] is not None and actual is not None:
            required = float(rules[key])
            if float(actual) < required:
                violations.append(
                    f"{key}: actual {float(actual):.4f} < required {required:.4f}"
                )
    maximum_map = {
        "maxCer": aggregate.get("cer"),
        "maxFalseStable": aggregate.get("falseStable"),
        "maxWrongStableRate": aggregate.get("wrongStableRate"),
        "maxLatencyP95Ms": latency.get("p95"),
        "maxFramesToStableP95": frames.get("p95"),
    }
    for key, actual in maximum_map.items():
        if key in rules and rules[key] is not None and actual is not None:
            limit = float(rules[key])
            if float(actual) > limit:
                violations.append(
                    f"{key}: actual {float(actual):.4f} > limit {limit:.4f}"
                )
    return violations


def _history_row(report: Dict[str, Any], report_path: Path, history_path: Path) -> str:
    metrics = report.get("metrics", {})
    aggregate = metrics.get("aggregate", {})
    latency = metrics.get("latency", {})
    frames = metrics.get("framesToStable", {})
    relative = os.path.relpath(report_path, history_path.parent)
    return (
        f"| {report.get('run', {}).get('timestamp')} | "
        f"{report.get('run', {}).get('stage')} | "
        f"{report.get('run', {}).get('label')} | "
        f"`{report.get('environment', {}).get('gitCommit')}` | "
        f"{_fmt_fraction(aggregate.get('exactMatch'))} | "
        f"{_fmt_fraction(aggregate.get('cer'))} | "
        f"{_fmt_fraction(aggregate.get('countryTop1'))} | "
        f"{_fmt_fraction(aggregate.get('countryTop3'))} | "
        f"{_fmt_fraction(aggregate.get('falseStable'))} | "
        f"{_fmt_ms(latency.get('p50'))} | "
        f"{_fmt_ms(latency.get('p95'))} | "
        f"{_fmt_frames(frames.get('p50'))} | "
        f"`{str(report.get('corpus', {}).get('manifestSha256'))[:12]}…` | "
        f"[json]({relative}) |"
    )


def _update_history(report: Dict[str, Any], report_path: Path, history_path: Path) -> None:
    header = [
        "# Benchmark History",
        "",
        "Лента сохранённых прогонов. `BASELINE.json` — неизменяемая точка отсчёта этапа 0.",
        "Сравнить любой прогон с эталоном: "
        "`python scripts/bench/metrics.py --compare bench/results/BASELINE.json --with <report>`.",
        "",
        "| Дата | Стадия | Label | Commit | Exact-match | CER | Country top-1 | "
        "Country top-3 | False-stable | Latency p50 | Latency p95 | "
        "Frames→stable p50 | Manifest SHA | Отчёт |",
        "|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    row = _history_row(report, report_path, history_path)
    if history_path.exists():
        content = history_path.read_text(encoding="utf-8").rstrip("\n")
        lines = content.splitlines()
        existing = set(lines)
        if row not in existing:
            lines.append(row)
        history_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    else:
        history_path.parent.mkdir(parents=True, exist_ok=True)
        history_path.write_text("\n".join(header + [row]) + "\n", encoding="utf-8")


def save_report(
    report: Dict[str, Any], report_dir: Path
) -> Tuple[Path, Optional[Path]]:
    runs_dir = report_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    run_id = report.get("run", {}).get("id", "run")
    base = runs_dir / f"{run_id}.json"
    path = base
    counter = 2
    while path.exists():
        path = runs_dir / f"{run_id}__{counter}.json"
        counter += 1
    path.write_text(
        json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    # BASELINE.json is an immutable copy of the first saved run.
    baseline_path = report_dir / "BASELINE.json"
    baseline_written: Optional[Path] = None
    if not baseline_path.exists():
        shutil.copyfile(path, baseline_path)
        baseline_written = baseline_path
    _update_history(report, path, report_dir / "HISTORY.md")
    return path, baseline_written


def _print_report_summary(report: Dict[str, Any], saved_path: Optional[Path]) -> None:
    aggregate = report["metrics"]["aggregate"]
    latency = report["metrics"]["latency"]
    frames = report["metrics"]["framesToStable"]
    if saved_path:
        print(f"Report saved: {saved_path}")
    print(
        f"Exact-match: {_fmt_fraction(aggregate.get('exactMatch'))} | "
        f"CER: {_fmt_fraction(aggregate.get('cer'))} | "
        f"Country top-1/top-3: {_fmt_fraction(aggregate.get('countryTop1'))}/"
        f"{_fmt_fraction(aggregate.get('countryTop3'))} | "
        f"False-stable: {_fmt_fraction(aggregate.get('falseStable'))}"
    )
    print(
        f"Latency p50/p95: {_fmt_ms(latency.get('p50'))}/{_fmt_ms(latency.get('p95'))} | "
        f"Frames→stable p50/p95: {_fmt_ms(frames.get('p50'))}/{_fmt_ms(frames.get('p95'))} | "
        f"Failures: {len(report.get('failures', []))}"
    )
    for group in ("byFamily", "byCountry", "byDifficulty"):
        values = report["metrics"].get(group, {})
        if values:
            parts = [
                f"{key}: {item.get('count')} (exact {_fmt_fraction(item.get('exactMatch'))})"
                for key, item in values.items()
            ]
            print(f"{group}: " + "; ".join(parts))


def _default_manifest_path() -> Path:
    config = load_yaml(BENCH_DIR / "corpus.yaml")
    version = config.get("version", "v1")
    return CORPUS_ROOT / str(version) / "manifest.json"


def _load_predictions_meta(predictions_path: Path) -> Dict[str, Any]:
    meta_path = predictions_path.with_suffix(".meta.json")
    if meta_path.exists():
        try:
            return json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compute and compare Stage 0 OCR benchmark metrics"
    )
    parser.add_argument(
        "--predictions",
        type=Path,
        help="Path to predictions.jsonl written by e2e/bench/run.spec.ts",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Path to corpus manifest.json (default: cache corpus/v2)",
    )
    parser.add_argument("--label", default="run", help="Run label (e.g. baseline)")
    parser.add_argument("--stage", type=int, default=0, help="Refactoring stage number")
    parser.add_argument(
        "--pipeline-id", default="opencv+tesseract", help="Pipeline identifier"
    )
    parser.add_argument(
        "--pipeline-version",
        default=None,
        help="Pipeline version (default: package.json version)",
    )
    parser.add_argument(
        "--model", default="tesseract.js-eng", help="Recognizer/model identifier"
    )
    parser.add_argument(
        "--report-dir",
        type=Path,
        default=DEFAULT_REPORT_DIR,
        help="Directory for BASELINE.json/HISTORY.md/runs (default: bench/results/v2)",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Compute and print metrics without writing report/HISTORY",
    )
    parser.add_argument(
        "--thresholds",
        type=Path,
        default=DEFAULT_THRESHOLDS_PATH,
        help="Path to thresholds YAML (default: bench/thresholds.yaml)",
    )
    parser.add_argument(
        "--no-thresholds",
        action="store_true",
        help="Disable regression threshold checks",
    )
    parser.add_argument("--compare", type=Path, help="OLD report JSON to compare")
    parser.add_argument(
        "--with", dest="with_report", type=Path, help="NEW report JSON to compare"
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.compare:
        if not args.with_report:
            print("--compare requires --with <new-report.json>", file=sys.stderr)
            return 2
        old = _load_manifest(args.compare)
        new = _load_manifest(args.with_report)
        table, valid = compare_reports(old, new)
        print(table)
        if not valid:
            print(
                "WARNING: comparison is INCOMPARABLE because manifestSha256 differs.",
                file=sys.stderr,
            )
        exit_code = 0
        if not args.no_thresholds:
            violations = evaluate_thresholds(
                new, load_thresholds() if args.thresholds == DEFAULT_THRESHOLDS_PATH
                else load_yaml(args.thresholds)
            )
            for violation in violations:
                print(f"THRESHOLD FAIL: {violation}", file=sys.stderr)
            if violations:
                exit_code = 1
        return exit_code

    if not args.predictions:
        print("Provide --predictions <predictions.jsonl> or --compare OLD --with NEW", file=sys.stderr)
        return 2
    if not args.predictions.exists():
        print(f"Predictions file not found: {args.predictions}", file=sys.stderr)
        return 2
    manifest_path = args.manifest or _default_manifest_path()
    if not manifest_path.exists():
        print(
            f"Manifest not found: {manifest_path}. Run build_corpus.py first or pass --manifest.",
            file=sys.stderr,
        )
        return 2
    manifest = _load_manifest(manifest_path)
    predictions, stats = _load_predictions(args.predictions)
    meta = _load_predictions_meta(args.predictions)
    pipeline_version = args.pipeline_version
    if pipeline_version is None:
        try:
            pipeline_version = json.loads(
                (REPO_ROOT / "package.json").read_text(encoding="utf-8")
            ).get("version", "unknown")
        except Exception:
            pipeline_version = "unknown"
    report = compute_report(
        manifest,
        predictions,
        manifest_path=manifest_path,
        predictions_meta=meta,
        prediction_stats=stats,
        label=args.label,
        stage=args.stage,
        pipeline_id=args.pipeline_id,
        pipeline_version=pipeline_version,
        model=args.model,
    )
    saved_path: Optional[Path] = None
    baseline_written: Optional[Path] = None
    if not args.no_save:
        saved_path, baseline_written = save_report(report, args.report_dir)
    _print_report_summary(report, saved_path)
    if baseline_written:
        print(f"BASELINE.json created from first saved run: {baseline_written}")

    exit_code = 0
    if not args.no_thresholds:
        thresholds_path = args.thresholds
        thresholds = (
            load_thresholds()
            if thresholds_path == DEFAULT_THRESHOLDS_PATH
            else load_yaml(thresholds_path)
        )
        violations = evaluate_thresholds(report, thresholds)
        for violation in violations:
            print(f"THRESHOLD FAIL: {violation}", file=sys.stderr)
        if violations:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        raise SystemExit(130)
