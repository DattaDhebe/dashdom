"""Offline tests for the three-site script-count comparison. No worker is launched."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_counts as study


def response(row, limit):
    stats = dict(subrequests=0, blocked_by_robots=0, over_budget=0)
    if limit != 64:
        stats["max_scripts"] = limit
    page = dict(url=row["url"], depth=0, status=200, title="private title",
                control=dict(texts=[row["contains"]], initialized=False, script_candidates=limit + 1),
                script_issues=dict(blocked_sources=0, failed_sources=0, exceptions=0),
                error="javascript")
    return dict(robots_status=200, delay_ms=2000, blocked=0, pages=[page], javascript=stats)


class ScriptCounts(unittest.TestCase):
    def setUp(self):
        self.rows = study.plan()
        self.row = self.rows[0]

    def test_selection_and_plan_are_pinned(self):
        self.assertEqual([r["id"] for r in self.rows], ["nextjs.org", "home.cern", "www.usgs.gov"])
        self.assertNotEqual(study.PLAN_SHA256, study.live.PLAN_SHA256)
        self.assertNotEqual(study.digest(self.rows[::-1]), study.PLAN_SHA256)
        with patch.object(study.r, "read", return_value={}), self.assertRaises(ValueError):
            study.plan()
        with patch.object(study, "LIMITS", (64, 128)), self.assertRaises(ValueError):
            study.plan()
        with patch.object(study.live, "OPTIONS", []), self.assertRaises(ValueError):
            study.plan()

    @patch.object(study.live.subprocess, "run")
    def test_confined_arguments_and_count_sentinels(self, run):
        for limit in (64, 256):
            run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(response(self.row, limit)))
            result = study.attempt("test-binary", self.row, limit)
            self.assertEqual(result["candidates"], limit + 1)
            self.assertTrue(result["candidate_lower_bound"])
            self.assertEqual(result["result"], "javascript")
            args, kwargs = run.call_args
            argv = args[0]
            self.assertIn(str(study.live.SANDBOX), argv)
            self.assertEqual(kwargs["timeout"], 80)
            self.assertEqual(set(kwargs["env"]), {"LANG", "TOKIO_WORKER_THREADS"})
            self.assertEqual(argv[argv.index("test-binary") + 1:], [
                "--https-only", "--allow-origin", "https://nextjs.org", "--json-errors",
                "crawl", "https://nextjs.org/docs", "--language", "en", "--extract", "title",
                "--max-pages", "3", "--max-depth", "0", "--concurrency", "1",
                "--delay-ms", "2000", "--javascript", "--max-subrequests", "8",
                "--idle-ms", "300", "--compare-static", "--limit", "100",
                "--recover-scripts", "--retries", "0",
                *([] if limit == 64 else ["--max-scripts", "256"])])

    def test_clean_partial_and_redaction(self):
        report = response(self.row, 256)
        page = report["pages"][0]
        del page["error"]
        page["control"].update(initialized=True, script_candidates=256)
        page["texts"] = ["private result Next.js"]
        result = study.classify(self.row, 256, report)
        self.assertFalse(result["candidate_lower_bound"])
        self.assertEqual(result["result"], "matched")
        page["script_issues"]["exceptions"] = 1
        result = study.classify(self.row, 256, report)
        self.assertEqual(result["result"], "partial_match")
        for text in ("private", "Next.js", "https://"):
            self.assertNotIn(text, json.dumps(result))

    @patch.object(study.live, "command")
    def test_denied_seed_access_and_timeout_are_first_attempts(self, command):
        denied = dict(robots_status=200, blocked=1, pages=[], delay_ms=60000)
        command.side_effect = [
            subprocess.CompletedProcess([], 0, stdout=json.dumps(denied)),
            subprocess.CompletedProcess([], 1, stderr=b'{"diagnostic":{"stage":"policy","detail":"secret"}}'),
            subprocess.TimeoutExpired("worker", 80),
            subprocess.CompletedProcess([], 0, stdout=b'{"pages":[],"pages":[]}'),
        ]
        results = [study.attempt(None, self.row, 256) for _ in range(4)]
        self.assertEqual([case["result"] for case in results],
                         ["robots_denied", "access_policy", "worker_timeout", "invalid_report"])
        self.assertNotIn("secret", json.dumps(results))
        self.assertEqual(command.call_count, 4)

    def test_reject_policy_drift_and_conflicting_measurements(self):
        for change in (
            lambda report: report.update(delay_ms=1999),
            lambda report: report.update(retry_failures=[{}]),
            lambda report: report["pages"][0].update(url="https://other.example/"),
            lambda report: report["pages"][0].update(attempt=2),
            lambda report: report["javascript"].update(subrequests=9),
            lambda report: report["javascript"].update(subrequests=1),
            lambda report: report["javascript"].pop("max_scripts"),
            lambda report: report["pages"][0].pop("script_issues"),
            lambda report: report["pages"][0]["control"].update(script_candidates=258),
            lambda report: report["pages"][0]["control"].update(initialized=True),
        ):
            report = response(self.row, 256)
            change(report)
            with self.assertRaises(ValueError):
                study.classify(self.row, 256, report)
        with self.assertRaises(ValueError):
            study.classify(self.row, 64, response(self.row, 256))

    @patch("builtins.print")
    @patch.object(study, "time")
    @patch.object(study.collector, "persist")
    @patch.object(study.live, "command")
    def test_one_sequential_pass_per_limit_with_revisit_gap(self, command, persist, clock, _print):
        states = []
        persist.side_effect = lambda _, report: states.append(copy.deepcopy(report))
        # First visits finish at 10, 20, 30 seconds. The 256 arm starts at 70, 80, 90.
        clock.monotonic.side_effect = [10, 20, 30, 30, 75, 75, 83, 83, 92]
        command.side_effect = [
            subprocess.CompletedProcess([], 0, stdout=b"dashdom 2.1.0"),
            subprocess.CompletedProcess([], 0, stdout=b"--max-scripts"),
            *(subprocess.CompletedProcess([], 0, stdout=json.dumps(response(row, limit)))
              for limit in (64, 256) for row in self.rows),
        ]
        output = MagicMock()
        env = dict(GITHUB_ACTIONS="true", GITHUB_SHA="a" * 40, GITHUB_RUN_ID="12", GITHUB_RUN_ATTEMPT="1")
        with patch.object(study.sys, "platform", "linux"), patch.dict(study.os.environ, env), \
                patch.object(study.os, "geteuid", return_value=42, create=True):
            study.run_live(self.rows, Path(__file__), output)
        output.open.assert_called_once_with("xb")
        self.assertEqual([call.args[0] for call in clock.sleep.call_args_list], [40, 5, 7])
        self.assertEqual(command.call_count, 8)
        self.assertEqual(states[0]["cases"][0]["result"], "interrupted")
        report = states[-1]
        self.assertTrue(report["valid"])
        self.assertEqual(report["github_run_id"], "12")
        self.assertEqual(report["public_corpus_credit"], 0)
        self.assertEqual([(c["id"], c["max_scripts"]) for c in report["cases"]],
                         [(r["id"], limit) for limit in (64, 256) for r in self.rows])
        self.assertEqual(report["summary"]["256"]["outcomes"], {"javascript": 3})

    @patch("builtins.print")
    def test_invalid_report_preserved_and_stops_collection(self, _print):
        measure = MagicMock(return_value={"result": "invalid_report"})
        report = dict(cases=[], valid=False)
        with self.assertRaises(ValueError):
            study.collect(self.rows, report, measure, MagicMock())
        measure.assert_called_once_with(self.row, 64)
        self.assertEqual(report["cases"][0]["result"], "invalid_report")
        self.assertFalse(report["valid"])

    @patch.object(study.live, "command")
    def test_offline_by_default_and_preflight_fails_closed(self, command):
        with patch("builtins.print"):
            study.main([])
        command.assert_not_called()
        command.return_value = subprocess.CompletedProcess([], 1, stderr=b"unavailable")
        with patch.object(study.sys, "platform", "linux"), \
                patch.object(study.os, "geteuid", return_value=42, create=True), self.assertRaises(ValueError):
            study.run_live(self.rows, Path(__file__), MagicMock())
        self.assertEqual(command.call_count, 1)
        self.assertEqual(command.call_args.args[1], ["--version"])


if __name__ == "__main__":
    unittest.main()
