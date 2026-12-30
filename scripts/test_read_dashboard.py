"""Offline checks for ordered, independently identified public read reports."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_read_dashboard as dashboard


class ReadReports(unittest.TestCase):
    folder = dashboard.DOCS / "results/web-reads"

    def setUp(self):
        self.report = json.loads((self.folder / "recovery.json").read_bytes())

    def verify_copy(self, name="recovery"):
        path = Mock(spec=Path, stem=name)
        path.name = name + ".json"
        path.read_bytes.return_value = json.dumps(self.report).encode()
        return dashboard.validate(path, "recover")

    def test_historical_reports_still_validate(self):
        for name, policy, count in (("baseline", "strict", 17), ("recovery", "recover", 16)):
            with self.subTest(name=name):
                report = dashboard.validate(self.folder / f"{name}.json", policy)
                self.assertEqual(report["summary"]["matched"], count)

    def test_outcomes_on_the_same_100_hosts(self):
        latest = dashboard.validate(self.folder / "ac42533.json", "recover")
        earlier = dashboard.validate(self.folder / "recovery.json", "recover")
        kinds = {"matched": "clean", "partial_match": "partial"}
        pairs = {}
        for old, new in zip(earlier["cases"], latest["cases"], strict=True):
            self.assertEqual(old["id"], new["id"])
            key = tuple(kinds.get(row["result"], "missed") for row in (old, new))
            pairs[key] = pairs.get(key, 0) + 1
        self.assertEqual(pairs, {
            ("clean", "clean"): 16, ("partial", "partial"): 31, ("partial", "missed"): 1,
            ("missed", "clean"): 2, ("missed", "partial"): 2, ("missed", "missed"): 48,
        })
        self.assertEqual(latest["summary"]["partial_already_in_html"], 33)

    def test_recovery_runs_cannot_be_substituted(self):
        with self.assertRaises(ValueError):
            self.verify_copy(dashboard.LATEST)
        for field, value in (("github_sha", "0" * 40), ("github_run_id", "1"),
                             ("version", "dashdom 2.0.0"), ("binary_sha256", "missing"),
                             ("finished", self.report["started"]), ("script_policy", "strict")):
            with self.subTest(field=field):
                original = self.report[field]
                self.report[field] = value
                with self.assertRaises(ValueError):
                    self.verify_copy()
                self.report[field] = original

    def test_recomputed_counts_cannot_hide_duplicates_or_reordering(self):
        rows = self.report["cases"]
        for changed in ([rows[0], *rows[:-1]], list(reversed(rows)), rows[:-1]):
            with self.subTest(first=changed[0]["id"], count=len(changed)):
                self.report["cases"] = changed
                self.report["summary"] = dashboard.live.summarize(changed)
                with self.assertRaises(ValueError):
                    self.verify_copy()

    def test_recovery_match_must_retain_script_diagnostics(self):
        row = next(row for row in self.report["cases"] if row["result"] == "partial_match")
        row["result"] = "matched"
        for key in dashboard.ISSUES:
            del row[key]
        self.report["summary"] = dashboard.live.summarize(self.report["cases"])
        with self.assertRaises(ValueError):
            self.verify_copy()


if __name__ == "__main__":
    unittest.main()
