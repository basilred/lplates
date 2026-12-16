import unittest
from typing import Any, Dict, List

from common import sha256_text
from selection import (
    build_train_pool,
    group_key,
    limit_frames_per_group,
    select_eval_candidates,
    split_for,
)


def _candidates(count: int = 160) -> List[Dict[str, Any]]:
    result = []
    for index in range(count):
        result.append(
            {
                "source": "unit-source",
                "country": "by",
                "expected": f"{1000 + index}AB7",
                "relImage": f"train/img/{index:04d}.png",
                "sourceSplit": "train",
                "difficulty": ("clean", "medium", "hard")[index % 3],
                "tags": [],
                "phash": sha256_text(f"phash-{index}")[:16],
            }
        )
    return result


class SelectTest(unittest.TestCase):
    def _config(self):
        return {
            "seed": 42,
            "split": {"evalGroupPercent": 50},
            "dedup": {"maxFramesPerPlate": 2, "phashHamming": 4},
            "countryFamilies": {"by": "by"},
            "quotas": {
                "by": {"total": 6, "clean": 2, "medium": 2, "hard": 2}
            },
        }

    def test_split_is_by_plate_group_not_frame(self):
        candidates = _candidates(80)
        groups = {}
        for candidate in candidates:
            groups.setdefault(group_key(candidate), set()).add(
                split_for(candidate, 50)
            )
        self.assertTrue(all(len(values) == 1 for values in groups.values()))

    def test_eval_selection_is_deterministic_and_balanced(self):
        config = self._config()
        candidates = _candidates()
        first, warnings_first = select_eval_candidates(candidates, config)
        second, warnings_second = select_eval_candidates(candidates, config)
        self.assertEqual(
            [item["relImage"] for item in first],
            [item["relImage"] for item in second],
        )
        self.assertEqual(warnings_first, warnings_second)
        self.assertEqual(len(first), 6)
        self.assertEqual(
            {difficulty: sum(1 for item in first if item["difficulty"] == difficulty)
             for difficulty in ("clean", "medium", "hard")},
            {"clean": 2, "medium": 2, "hard": 2},
        )
        self.assertEqual(warnings_first, [])

    def test_eval_excludes_label_suspect(self):
        config = self._config()
        candidates = _candidates()
        for index, candidate in enumerate(candidates):
            if index % 2 == 0:
                candidate["tags"] = ["label-suspect"]
        selected, _warnings = select_eval_candidates(candidates, config)
        self.assertTrue(all("label-suspect" not in item["tags"] for item in selected))

    def test_train_pool_has_no_group_leak(self):
        config = self._config()
        candidates = _candidates()
        eval_selected, _warnings = select_eval_candidates(candidates, config)
        train_pool, meta = build_train_pool(candidates, eval_selected, config)
        eval_groups = {group_key(item) for item in eval_selected}
        train_groups = {group_key(item) for item in train_pool}
        self.assertFalse(eval_groups & train_groups)
        self.assertEqual(meta["count"], len(train_pool))
        self.assertGreater(meta["count"], 0)

    def test_frame_limit_per_group(self):
        candidates = []
        for index in range(10):
            candidates.append(
                {
                    "source": "unit",
                    "expected": "SAME",
                    "relImage": f"frame-{index}.png",
                    "phash": sha256_text(f"same-{index}")[:16],
                }
            )
        limited = limit_frames_per_group(
            candidates, seed=1, max_frames=2, phash_threshold=4
        )
        self.assertLessEqual(len(limited), 2)


if __name__ == "__main__":
    unittest.main()
