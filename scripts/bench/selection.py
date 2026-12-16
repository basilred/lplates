"""Deterministic plate-group splitting and stratified eval/train selection."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from common import sha256_text
from quality import phash_distance


def group_key(candidate: Dict[str, Any]) -> str:
    """Identity of a plate (normalized text + source), independent of frame."""
    return sha256_text(f"{candidate['source']}|{candidate['expected']}")


def split_for(candidate: Dict[str, Any], eval_group_percent: int) -> str:
    key = group_key(candidate)
    bucket = int(key[:8], 16) % 100
    return "eval" if bucket < eval_group_percent else "train"


def _seed_order(seed: int, candidate: Dict[str, Any]) -> str:
    return sha256_text(
        f"{seed}|{candidate['source']}|{candidate['expected']}|{candidate['relImage']}"
    )


def limit_frames_per_group(
    candidates: Sequence[Dict[str, Any]],
    *,
    seed: int,
    max_frames: int,
    phash_threshold: int,
) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for candidate in candidates:
        grouped.setdefault(group_key(candidate), []).append(candidate)
    result: List[Dict[str, Any]] = []
    for key in sorted(grouped):
        frames = sorted(grouped[key], key=lambda item: _seed_order(seed, item))
        picked: List[Dict[str, Any]] = []
        for frame in frames:
            if len(picked) >= max_frames:
                break
            if any(
                phash_distance(frame["phash"], previous["phash"]) <= phash_threshold
                for previous in picked
            ):
                continue
            picked.append(frame)
        result.extend(picked)
    result.sort(key=lambda item: _seed_order(seed, item))
    return result


def _phash_far_enough(
    candidate: Dict[str, Any],
    selected_phashes: Sequence[str],
    threshold: int,
) -> bool:
    return all(
        phash_distance(candidate["phash"], other) > threshold
        for other in selected_phashes
    )


def select_eval_candidates(
    candidates: Sequence[Dict[str, Any]],
    config: Dict[str, Any],
    *,
    selected_catalog: Optional[Set[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Select 300-eligible eval candidates from plate-disjoint eval groups."""
    seed = int(config.get("seed", 42))
    eval_percent = int(config.get("split", {}).get("evalGroupPercent", 25))
    dedup = config.get("dedup", {})
    max_frames = int(dedup.get("maxFramesPerPlate", 2))
    phash_threshold = int(dedup.get("phashHamming", 6))
    quotas = config.get("quotas", {})
    families = config.get("countryFamilies", {})

    warnings: List[str] = []
    selected: List[Dict[str, Any]] = []
    selected_ids: Set[str] = set()
    selected_phashes: List[str] = []
    selected_group_counts: Dict[str, int] = {}
    selected_catalog = selected_catalog or set()

    eval_candidates = [
        candidate
        for candidate in candidates
        if split_for(candidate, eval_percent) == "eval"
        and "label-suspect" not in (candidate.get("tags") or [])
        and candidate.get("relImage") not in selected_catalog
    ]

    for country in sorted(quotas):
        allocation = quotas[country]
        total_target = int(allocation.get("total", 0))
        if total_target <= 0:
            continue
        country_candidates = [
            candidate for candidate in eval_candidates if candidate.get("country") == country
        ]
        limited = limit_frames_per_group(
            country_candidates,
            seed=seed,
            max_frames=max_frames,
            phash_threshold=phash_threshold,
        )
        by_difficulty: Dict[str, List[Dict[str, Any]]] = {}
        for candidate in limited:
            by_difficulty.setdefault(candidate["difficulty"], []).append(candidate)

        picked_for_country = 0

        def try_pick(candidate: Dict[str, Any]) -> bool:
            nonlocal picked_for_country
            unique_id = (
                f"{candidate['source']}|{candidate['relImage']}"
            )
            if unique_id in selected_ids:
                return False
            key = group_key(candidate)
            if selected_group_counts.get(key, 0) >= max_frames:
                return False
            if not _phash_far_enough(candidate, selected_phashes, phash_threshold):
                return False
            selected.append(dict(candidate, family=families.get(country, country)))
            selected_ids.add(unique_id)
            selected_phashes.append(candidate["phash"])
            selected_group_counts[key] = selected_group_counts.get(key, 0) + 1
            picked_for_country += 1
            return True

        for difficulty in ("clean", "medium", "hard"):
            target = int(allocation.get(difficulty, 0))
            pool = sorted(
                by_difficulty.get(difficulty, []),
                key=lambda item: _seed_order(seed, item),
            )
            got = 0
            for candidate in pool:
                if got >= target:
                    break
                if try_pick(candidate):
                    got += 1
            if got < target:
                warnings.append(
                    f"{country}: {difficulty} quota short by {target - got} "
                    f"(target {target}, available {len(pool)})"
                )

        if picked_for_country < total_target:
            fallback = sorted(
                [
                    candidate
                    for candidate in limited
                    if f"{candidate['source']}|{candidate['relImage']}" not in selected_ids
                ],
                key=lambda item: _seed_order(seed, item),
            )
            filled = 0
            for candidate in fallback:
                if picked_for_country >= total_target:
                    break
                if try_pick(candidate):
                    filled += 1
            if picked_for_country < total_target:
                warnings.append(
                    f"{country}: total quota short by "
                    f"{total_target - picked_for_country} "
                    f"(target {total_target}, selected {picked_for_country})"
                )
            elif filled:
                warnings.append(
                    f"{country}: filled {filled} slot(s) from other difficulty buckets"
                )

    return selected, warnings


def build_train_pool(
    candidates: Sequence[Dict[str, Any]],
    eval_selected: Sequence[Dict[str, Any]],
    config: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Return the hash-disjoint training pool with frame/pHash limits."""
    seed = int(config.get("seed", 42))
    eval_percent = int(config.get("split", {}).get("evalGroupPercent", 25))
    dedup = config.get("dedup", {})
    max_frames = int(dedup.get("maxFramesPerPlate", 2))
    phash_threshold = int(dedup.get("phashHamming", 6))
    families = config.get("countryFamilies", {})

    eval_groups = {group_key(candidate) for candidate in eval_selected}
    train_candidates = [
        dict(candidate, family=families.get(candidate["country"], candidate["country"]))
        for candidate in candidates
        if split_for(candidate, eval_percent) == "train"
    ]
    limited = limit_frames_per_group(
        train_candidates,
        seed=seed,
        max_frames=max_frames,
        phash_threshold=phash_threshold,
    )

    # Defensive leak guard: the same plate group must never be in both splits.
    leak = [item for item in limited if group_key(item) in eval_groups]
    if leak:
        raise AssertionError(
            f"Leakage guard failed: {len(leak)} train frame(s) share plate groups with eval"
        )

    limited.sort(
        key=lambda item: (
            item.get("country", ""),
            item["source"],
            item["expected"],
            item["relImage"],
        )
    )
    all_groups = {group_key(candidate) for candidate in candidates}
    eval_bucket_groups = {
        group_key(candidate)
        for candidate in candidates
        if split_for(candidate, eval_percent) == "eval"
    }
    meta = {
        "count": len(limited),
        "groups": len({group_key(item) for item in limited}),
        "allValidRecords": len(candidates),
        "allGroups": len(all_groups),
        "evalBucketGroups": len(eval_bucket_groups),
        "trainBucketGroups": len(all_groups - eval_bucket_groups),
        "maxFramesPerPlate": max_frames,
        "phashHamming": phash_threshold,
    }
    return limited, meta
