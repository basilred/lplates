import json
import tempfile
import unittest
from pathlib import Path

from metrics import (
    compare_reports,
    compute_report,
    evaluate_thresholds,
    levenshtein,
    percentile,
    save_report,
)


def _manifest(sha: str = "a" * 64):
    entries = [
        {
            "id": "ru-0001",
            "family": "ru",
            "country": "ru",
            "expected": "A123BC77",
            "negative": False,
            "difficulty": "clean",
        },
        {
            "id": "cz-0001",
            "family": "eu",
            "country": "cz",
            "expected": "1A23456",
            "negative": False,
            "difficulty": "hard",
        },
        {
            "id": "neg-0001",
            "family": "negative",
            "country": "negative",
            "expected": "",
            "negative": True,
            "difficulty": "negative",
        },
    ]
    return {
        "schemaVersion": 1,
        "corpusVersion": "v1",
        "seed": 42,
        "manifestSha256": sha,
        "counts": {"total": 3},
        "entries": entries,
    }


def _predictions(**overrides):
    base = {
        "ru-0001": {
            "id": "ru-0001",
            "got": "A123BC77",
            "stable": True,
            "ms": 150.0,
            "frames": 3,
        },
        "cz-0001": {
            "id": "cz-0001",
            "got": "1A23457",
            "stable": True,
            "ms": 250.0,
            "frames": 5,
        },
        "neg-0001": {
            "id": "neg-0001",
            "got": "",
            "stable": False,
            "timedOut": True,
        },
    }
    base.update(overrides)
    return base


class MetricsTest(unittest.TestCase):
    def test_levenshtein_and_percentile(self):
        self.assertEqual(levenshtein("A123BC77", "A123BC77"), 0)
        self.assertEqual(levenshtein("A123BC77", "A123BC78"), 1)
        self.assertEqual(levenshtein("", "ABC"), 3)
        self.assertEqual(percentile([10, 20, 30], 0.5), 20)
        self.assertEqual(percentile([10, 20, 30, 40], 0.5), 25)

    def test_full_match_and_country_slices(self):
        report = compute_report(_manifest(), _predictions(), label="full")
        aggregate = report["metrics"]["aggregate"]
        self.assertEqual(aggregate["exactMatch"], 0.5)
        self.assertAlmostEqual(aggregate["cer"], 1 / 15, places=6)
        self.assertEqual(aggregate["countryTop1"], 1.0)
        self.assertEqual(aggregate["falseStable"], 0.0)
        self.assertEqual(report["metrics"]["byCountry"]["ru"]["exactMatch"], 1.0)
        self.assertAlmostEqual(report["metrics"]["byCountry"]["cz"]["cer"], 1 / 7, places=6)
        self.assertEqual(report["metrics"]["byDifficulty"]["clean"]["exactMatch"], 1.0)
        self.assertEqual(aggregate["stablePrecision"], 0.5)
        self.assertEqual(aggregate["wrongStableCount"], 1)
        self.assertEqual(aggregate["glyphCountMatchRate"], 0.0)
        self.assertEqual(report["metrics"]["latency"]["p50"], 200.0)
        self.assertEqual(report["metrics"]["framesToStable"]["p50"], 4.0)
        self.assertEqual(len(report["failures"]), 1)
        self.assertEqual(report["failures"][0]["id"], "cz-0001")

    def test_one_error_and_empty_result_are_failures(self):
        predictions = _predictions(
            **{
                "cz-0001": {
                    "id": "cz-0001",
                    "got": "1A23457",
                    "stable": True,
                    "ms": 100,
                    "frames": 2,
                },
                "ru-0001": {
                    "id": "ru-0001",
                    "got": "",
                    "stable": False,
                    "timedOut": True,
                },
            }
        )
        report = compute_report(_manifest(), predictions)
        failures = {item["id"]: item for item in report["failures"]}
        self.assertEqual(failures["ru-0001"]["category"], "empty-result")
        self.assertEqual(failures["cz-0001"]["category"], "exact-mismatch")
        categories = {item["category"] for item in report["failures"]}
        self.assertIn("exact-mismatch", categories)

    def test_glyph_count_match_rate(self):
        predictions = _predictions(
            **{
                "ru-0001": {
                    "id": "ru-0001",
                    "got": "A123BC77",
                    "stable": True,
                    "ms": 100,
                    "frames": 2,
                    "glyphCount": 8,
                },
                "cz-0001": {
                    "id": "cz-0001",
                    "got": "1A23456",
                    "stable": True,
                    "ms": 100,
                    "frames": 2,
                    "glyphCount": 7,
                },
            }
        )
        report = compute_report(_manifest(), predictions)
        self.assertEqual(report["metrics"]["aggregate"]["glyphCountMatchRate"], 1.0)

    def test_country_metrics_prefer_prediction_hypotheses(self):
        predictions = _predictions(
            **{
                "ru-0001": {
                    "id": "ru-0001",
                    "got": "A123BC77",
                    "stable": True,
                    "ms": 100,
                    "frames": 2,
                    "predictedCountry": "ua",
                    "countryHypotheses": ["ua", "ru"],
                }
            }
        )
        report = compute_report(_manifest(), predictions)
        self.assertEqual(report["metrics"]["aggregate"]["countryTop1"], 0.5)
        self.assertEqual(report["metrics"]["aggregate"]["countryTop3"], 1.0)

    def test_false_stable_on_negative(self):
        predictions = _predictions(
            **{
                "neg-0001": {
                    "id": "neg-0001",
                    "got": "A123BC77",
                    "stable": True,
                    "ms": 100,
                    "frames": 2,
                }
            }
        )
        report = compute_report(_manifest(), predictions)
        self.assertEqual(report["metrics"]["aggregate"]["falseStable"], 1.0)
        self.assertEqual(
            report["failures"][-1]["category"], "false-stable"
        )

    def test_country_mismatch_failure(self):
        predictions = _predictions(
            **{
                "ru-0001": {
                    "id": "ru-0001",
                    "got": "AA1122AX",
                    "stable": True,
                    "ms": 100,
                    "frames": 2,
                }
            }
        )
        report = compute_report(_manifest(), predictions)
        failures = {item["id"]: item for item in report["failures"]}
        self.assertEqual(failures["ru-0001"]["category"], "country-mismatch")
        self.assertEqual(report["metrics"]["aggregate"]["countryTop1"], 0.5)

    def test_save_report_creates_baseline_and_history_without_overwrite(self):
        report = compute_report(_manifest(), _predictions(), label="baseline")
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp)
            first, baseline = save_report(report, report_dir)
            self.assertEqual(first.name, report["run"]["id"] + ".json")
            self.assertEqual(baseline, report_dir / "BASELINE.json")
            baseline_before = baseline.read_text(encoding="utf-8")
            second_report = dict(report, run=dict(report["run"], id=report["run"]["id"] + "2"))
            second, again = save_report(second_report, report_dir)
            self.assertIsNone(again)
            self.assertNotEqual(first, second)
            self.assertTrue(first.exists())
            self.assertTrue(second.exists())
            self.assertEqual(
                baseline_before, baseline.read_text(encoding="utf-8")
            )
            self.assertIn("| baseline |", (report_dir / "HISTORY.md").read_text(encoding="utf-8"))

    def test_save_report_does_not_overwrite_same_run_id(self):
        report = compute_report(_manifest(), _predictions(), label="baseline")
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp)
            first, _ = save_report(report, report_dir)
            second, _ = save_report(report, report_dir)
            self.assertNotEqual(first, second)
            self.assertIn("__2", second.name)

    def test_compare_valid_and_corpus_change(self):
        old = compute_report(_manifest(), _predictions(), label="before")
        new = compute_report(
            _manifest(),
            _predictions(
                **{
                    "cz-0001": {
                        "id": "cz-0001",
                        "got": "1A23456",
                        "stable": True,
                        "ms": 100,
                        "frames": 2,
                    }
                }
            ),
            label="after",
        )
        table, valid = compare_reports(old, new)
        self.assertTrue(valid)
        self.assertIn("100.0%", table)
        changed = compute_report(_manifest("b" * 64), _predictions(), label="changed")
        _table2, valid2 = compare_reports(old, changed)
        self.assertFalse(valid2)

    def test_thresholds_and_regression_exit(self):
        report = compute_report(_manifest(), _predictions(), label="run")
        rules = {
            "thresholds": {
                "minExactMatch": 0.8,
                "minStablePrecision": 0.9,
                "maxCer": 0.05,
                "maxLatencyP95Ms": 200,
                "maxFramesToStableP95": 10,
            }
        }
        violations = evaluate_thresholds(report, rules)
        self.assertEqual(len(violations), 4)
        self.assertTrue(any("minExactMatch" in item for item in violations))
        self.assertTrue(any("minStablePrecision" in item for item in violations))
        self.assertTrue(any("maxCer" in item for item in violations))
        self.assertTrue(any("maxLatencyP95Ms" in item for item in violations))


if __name__ == "__main__":
    unittest.main()
