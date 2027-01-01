"""Offline checks for ordered, independently identified public read reports."""

import json
from pathlib import Path
import re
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
        path.read_bytes.return_value = (json.dumps(self.report, indent=2) + "\n").encode()
        return dashboard.validate(path, "recover")

    def test_dashboard_links_and_integrity_match_all_registered_studies(self):
        self.assertEqual(set(dashboard.INTEGRITY), set(dashboard.RUNS))
        html = (dashboard.DOCS / "compatibility.html").read_text(encoding="utf-8")
        links = re.findall(r'<a href="\?run=(\w+)" id="\1">', html)
        self.assertEqual(links, list(reversed(dashboard.RUNS)))
        self.assertIn(f'id="raw" href="results/web-reads/{dashboard.LATEST}.json"', html)
        pins = json.loads(re.search(r'const integrity = (\{.*?\n\});', html, re.S)[1])
        self.assertEqual(pins, dashboard.INTEGRITY)
        studies = json.loads(re.search(r'const runs = (\{.*?\n\});', html, re.S)[1])
        self.assertEqual(set(studies), set(dashboard.RUNS))
        for name, run in dashboard.RUNS.items():
            with self.subTest(name=name):
                flags = {key: True for key in ("wider", "development") if getattr(run, key)}
                record = [run.commit, run.run_id, run.policy, run.version]
                self.assertEqual(studies[name], record + ([flags] if flags else []))
                if run.development:
                    self.assertEqual(name, run.commit[:7])
                    self.assertIn(f'id="{name}">Development · {name}</a>', html)
                dashboard.validate(self.folder / f"{name}.json", run.policy)

    def test_historical_reports_still_validate(self):
        for name, policy, count in (("baseline", "strict", 17), ("recovery", "recover", 16)):
            with self.subTest(name=name):
                report = dashboard.validate(self.folder / f"{name}.json", policy)
                self.assertEqual(report["summary"]["matched"], count)

    def test_changed_phrase_result_cannot_pass_with_recomputed_totals(self):
        self.report = json.loads((self.folder / "988061b.json").read_bytes())
        self.verify_copy("988061b")
        row = next(row for row in self.report["cases"] if row["id"] == "www.khanacademy.org")
        self.assertEqual(row["result"], "text_mismatch")
        row["result"] = "matched"
        self.report["summary"] = dashboard.live.summarize(self.report["cases"])
        self.assertEqual(self.report["summary"]["matched"], 17)
        with self.assertRaisesRegex(ValueError, "reviewed recording"):
            self.verify_copy("988061b")

    def test_v2_preview_outcomes_on_the_same_100_hosts(self):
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

    def test_v201_preserves_the_ordered_plan_and_records_separate_outcomes(self):
        previous = dashboard.validate(self.folder / "ac42533.json", "recover")
        current = dashboard.validate(self.folder / "988061b.json", "recover")
        self.assertEqual(current["binary_sha256"], "ec611b5af4d7fdf1ae7057840015ef4d39b725a8b132961839f9c2a0bce18441")
        kinds = {"matched": "clean", "partial_match": "partial"}
        pairs = {}
        for old, new in zip(previous["cases"], current["cases"], strict=True):
            self.assertEqual(old["id"], new["id"])
            key = tuple(kinds.get(row["result"], "missed") for row in (old, new))
            pairs[key] = pairs.get(key, 0) + 1
        self.assertEqual(pairs,
            {('clean', 'clean'): 16,
             ('clean', 'partial'): 2,
             ('missed', 'missed'): 35,
             ('missed', 'partial'): 14,
             ('partial', 'missed'): 1,
             ('partial', 'partial'): 32})
        summary = current["summary"]
        self.assertEqual(summary["already_in_html"], 16)
        self.assertEqual(summary["partial_already_in_html"], 48)

    def test_v201_cannot_reuse_an_earlier_recovery_report(self):
        self.report = json.loads((self.folder / "ac42533.json").read_bytes())
        with self.assertRaises(ValueError):
            self.verify_copy("988061b")
        self.report = json.loads((self.folder / "988061b.json").read_bytes())
        for field in ("github_sha", "github_run_id", "version"):
            with self.subTest(field=field):
                original = self.report[field]
                self.report[field] = json.loads((self.folder / "ac42533.json").read_bytes())[field]
                with self.assertRaises(ValueError):
                    self.verify_copy("988061b")
                self.report[field] = original

    def test_document_build_keeps_the_100_site_denominator(self):
        previous = dashboard.validate(self.folder / "988061b.json", "recover")
        current = dashboard.validate(self.folder / "256471c.json", "recover")
        self.assertEqual(current["binary_sha256"], "3aefe8f7bb3c411911115542cc04384d7348ca41b2b7831b26ac85e310ed41ff")
        self.assertEqual(current["plan_sha256"], previous["plan_sha256"])
        summary = current["summary"]
        self.assertEqual((summary["planned"], summary["matched"], summary["partial_matches"]), (100, 18, 45))
        self.assertEqual((summary["already_in_html"], summary["partial_already_in_html"]), (18, 45))
        pairs = list(zip(previous["cases"], current["cases"], strict=True))
        self.assertEqual([a["id"] for a, b in pairs if a["result"] != "matched" and b["result"] == "matched"],
                         ["doc.rust-lang.org", "www.ruby-lang.org", "fedoraproject.org"])
        self.assertEqual([a["id"] for a, b in pairs if a["result"] == "matched" and b["result"] != "matched"],
                         ["www.gnu.org"])

    def test_development_reports_with_the_same_version_keep_separate_outcomes(self):
        previous = dashboard.validate(self.folder / "256471c.json", "recover")
        current = dashboard.validate(self.folder / "bbfa588.json", "recover")
        self.assertEqual(current["version"], previous["version"])
        self.assertNotEqual(current["binary_sha256"], previous["binary_sha256"])
        self.assertEqual(current["binary_sha256"], "041ff4578b589d0859e8cf0c3caed2139f579a18227404d82faa670a9608cfd5")
        self.assertEqual(current["plan_sha256"], previous["plan_sha256"])
        summary = current["summary"]
        self.assertEqual((summary["planned"], summary["pages_with_control"]), (100, 82))
        self.assertEqual((summary["matched"], summary["partial_matches"]), (16, 43))
        self.assertEqual((summary["already_in_html"], summary["partial_already_in_html"]), (16, 43))
        lost = [(a["id"], b["result"]) for a, b in zip(previous["cases"], current["cases"], strict=True)
                if a["result"] == "matched" and b["result"] != "matched"]
        self.assertEqual(lost, [("archlinux.org", "access_request"), ("hi.wikipedia.org", "javascript")])
        self.report = previous
        with self.assertRaisesRegex(ValueError, "expected build and CI run"):
            self.verify_copy("bbfa588")

    def test_00e2b0d_keeps_partial_matches_and_script_failure_phases_separate(self):
        previous = dashboard.validate(self.folder / "bbfa588.json", "recover")
        report = dashboard.validate(self.folder / "00e2b0d.json", "recover")
        self.assertEqual(report["binary_sha256"], "ac5a0c93a691932a3067b17a523f3bd7c97f54a6f1e209dd08fcff95161d90a2")
        self.assertEqual(report["plan_sha256"], previous["plan_sha256"])
        summary = report["summary"]
        self.assertEqual((summary["planned"], summary["pages_with_control"]), (100, 84))
        self.assertEqual((summary["matched"], summary["partial_matches"]), (17, 48))
        self.assertEqual((summary["already_in_html"], summary["partial_already_in_html"]), (17, 48))
        phases = [dashboard.failure_phase(row) for row in report["cases"]]
        self.assertEqual(phases.count("During initialization"), 6)
        self.assertEqual(phases.count("After initialization"), 2)
        gained = [a["id"] for a, b in zip(previous["cases"], report["cases"], strict=True)
                  if a["result"] != "matched" and b["result"] == "matched"]
        self.assertEqual(gained, ["archlinux.org"])
        self.report = previous
        with self.assertRaisesRegex(ValueError, "expected build and CI run"):
            self.verify_copy("00e2b0d")

    def test_6b82827_counts_timeouts_and_keeps_original_html_matches_separate(self):
        previous = dashboard.validate(self.folder / "00e2b0d.json", "recover")
        report = dashboard.validate(self.folder / "6b82827.json", "recover")
        self.assertEqual(report["binary_sha256"], "de9b6bc582bfa4e836fae6e161c24b13a44c5f5942826d74b167150b13684e17")
        self.assertEqual(report["plan_sha256"], previous["plan_sha256"])
        summary = report["summary"]
        self.assertEqual((summary["planned"], summary["pages_with_control"]), (100, 84))
        self.assertEqual((summary["matched"], summary["partial_matches"]), (18, 46))
        self.assertEqual((summary["already_in_html"], summary["partial_already_in_html"]), (18, 46))
        self.assertEqual(summary["outcomes"]["timeout"], 9)
        changes = [(a["id"], a["result"], b["result"])
                   for a, b in zip(previous["cases"], report["cases"], strict=True)
                   if a["result"] != b["result"]]
        self.assertEqual(changes, [
            ("www.gnu.org", "access_error", "matched"),
            ("ubuntu.com", "partial_match", "timeout"),
            ("hi.wikipedia.org", "partial_match", "timeout"),
        ])
        self.report = previous
        with self.assertRaisesRegex(ValueError, "expected build and CI run"):
            self.verify_copy("6b82827")

    def test_5a448ef_counts_every_site_and_keeps_a_blocked_source_partial(self):
        previous = dashboard.validate(self.folder / "6b82827.json", "recover")
        report = dashboard.validate(self.folder / "5a448ef.json", "recover")
        self.assertEqual(report["binary_sha256"], "9f17da585be4635475c0af63d528c4afe8bf3eec8d3ec358140077bc7fa7d590")
        self.assertEqual(report["plan_sha256"], previous["plan_sha256"])
        summary = report["summary"]
        self.assertEqual((summary["planned"], summary["pages_with_control"], summary["static_matches"]), (100, 85, 81))
        self.assertEqual((summary["matched"], summary["partial_matches"]), (17, 48))
        self.assertEqual((summary["already_in_html"], summary["partial_already_in_html"]), (17, 48))
        changes = [(a["id"], a["result"], b["result"])
                   for a, b in zip(previous["cases"], report["cases"], strict=True)
                   if a["result"] != b["result"]]
        self.assertEqual(changes, [
            ("www.gnu.org", "matched", "request_failed"),
            ("ubuntu.com", "timeout", "partial_match"),
            ("www.esa.int", "partial_match", "javascript"),
            ("ocw.mit.edu", "javascript", "partial_match"),
            ("elpais.com", "http_status", "partial_match"),
        ])
        nhk = next(row for row in report["cases"] if row["id"] == "www.nhk.or.jp")
        self.assertEqual((nhk["exceptions"], nhk["blocked_sources"], nhk["result"]), (0, 1, "partial_match"))
        self.report = previous
        with self.assertRaisesRegex(ValueError, "expected build and CI run"):
            self.verify_copy("5a448ef")

    def test_0cdcfcc_keeps_all_three_changes_with_unchanged_totals(self):
        previous = dashboard.validate(self.folder / "5a448ef.json", "recover")
        report = dashboard.validate(self.folder / "0cdcfcc.json", "recover")
        self.assertEqual(report["binary_sha256"], "4e10bd772a9bfeebb97a6fa840ec2cab0e0ae8b0114e8c584b42f64b90ab1b7c")
        self.assertEqual(report["plan_sha256"], previous["plan_sha256"])
        summary = report["summary"]
        self.assertEqual((summary["planned"], summary["pages_with_control"], summary["static_matches"]), (100, 84, 80))
        self.assertEqual((summary["matched"], summary["partial_matches"]), (17, 48))
        self.assertEqual((summary["already_in_html"], summary["partial_already_in_html"]), (17, 48))
        changes = [(a["id"], a["result"], b["result"])
                   for a, b in zip(previous["cases"], report["cases"], strict=True)
                   if a["result"] != b["result"]]
        self.assertEqual(changes, [
            ("www.gnu.org", "request_failed", "access_error"),
            ("www.lemonde.fr", "javascript", "partial_match"),
            ("elpais.com", "partial_match", "http_status"),
        ])
        self.report = previous
        with self.assertRaisesRegex(ValueError, "expected build and CI run"):
            self.verify_copy("0cdcfcc")

    def test_script_failure_phase_requires_a_recorded_html_control(self):
        report = dashboard.validate(self.folder / "bbfa588.json", "recover")
        phases = [dashboard.failure_phase(row) for row in report["cases"]]
        self.assertEqual(phases.count("During initialization"), 5)
        self.assertEqual(phases.count("After initialization"), 7)
        self.assertEqual(phases.count(""), 88)
        for row in (dict(result="javascript"), dict(result="javascript", initialized=False),
                    dict(result="javascript", static_match=True, initialized=None),
                    dict(result="timeout", static_match=False, initialized=False)):
            with self.subTest(row=row):
                self.assertEqual(dashboard.failure_phase(row), "")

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
