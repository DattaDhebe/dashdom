"""Offline tests for the public read workflow protocol."""

from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_workflows as live


class TestPublicReads(unittest.TestCase):
    def setUp(self):
        self.row = live.plan()[0]
        self.row["contains"] = "learn now"
        self.page = {"status": 200, "texts": ["Learn\n NOW!"],
                     "control": {"texts": ["Please wait"], "script_candidates": 1,
                                 "initialized": True}}
        self.report = {"robots_status": 404, "blocked": 0, "pages": [self.page],
                       "javascript": {"subrequests": 2, "over_budget": 0,
                                      "blocked_by_robots": 0}}

    def check(self):
        return live.classify(self.row, self.report)

    def test_fixed_plan_and_languages(self):
        rows = live.plan()
        self.assertEqual(live.PLAN_SHA256, live.digest(rows))
        self.assertEqual(len(set(row["id"] for row in rows)), 100)
        self.assertEqual(list(Counter(row["group"] for row in rows).values()), [10] * 10)
        self.assertEqual(len(set(row["language"] for row in rows)), 11)
        rows[0]["selector"] = "body"
        self.assertNotEqual(live.PLAN_SHA256, live.digest(rows))

    def test_denied_seed_has_no_script_counters_or_match_credit(self):
        self.report = {"robots_status": 200, "blocked": 1, "pages": []}
        denied = self.check()
        self.assertEqual(denied, {"robots": 200, "subrequests": 0, "over_budget": 0,
                                  "denied": 0, "result": "robots_denied"})
        self.assertEqual(live.summarize([denied])["matched"], 0)
        self.report["blocked"] = 0
        with self.assertRaises(KeyError):
            self.check()
        self.report.update(blocked=1, pages=[self.page])
        with self.assertRaises(KeyError):
            self.check()

    def test_no_denominator_changes_or_static_credit_for_dynamic_result(self):
        added = self.check()
        self.page["control"]["texts"] = ["learn now"]
        both = self.check()
        self.page["texts"] = []
        lost = self.check()
        self.report.update(blocked=1, pages=[])
        blocked = self.check()
        stats = live.summarize([added, both, lost, blocked])
        self.assertEqual(stats["planned"], 4)
        self.assertEqual(stats["matched"], 2)
        self.assertEqual(stats["already_in_html"], 1)
        self.assertEqual(stats["appeared_after_scripts"], 1)
        self.assertEqual(stats["static_matches"], 2)
        self.assertEqual(stats["outcomes"], {"matched": 2, "lost_match": 1, "robots_denied": 1})

    def test_initialization_failure_keeps_control_and_redacts_text(self):
        self.page["error"] = "javascript"
        self.page["control"].update(initialized=False, texts=["learn now"])
        self.page["url"] = "secret"
        failure = self.check()
        self.assertTrue(failure["static_match"])
        self.assertFalse(failure["initialized"])
        self.assertEqual(failure["result"], "javascript")
        self.assertNotIn("secret", json.dumps(failure))
        self.assertNotIn("learn", json.dumps(failure))
        self.page["error"] = "secret"
        self.assertEqual(self.check()["result"], "other_error")

    def test_mismatches_redirects_and_limits(self):
        self.page["texts"] = []
        self.assertEqual(self.check()["result"], "selector_missing")
        self.page["texts"] = ["learn", "now"]
        self.assertEqual(self.check()["result"], "text_mismatch")
        self.page["status"] = 301
        self.assertEqual(self.check()["result"], "redirect")
        self.report["javascript"]["subrequests"] = 9
        with self.assertRaises(ValueError):
            self.check()

    def test_recovery_keeps_partial_results_out_of_strict_matches(self):
        issues = {"blocked_sources": 2, "failed_sources": 1, "exceptions": 0}
        self.page["script_issues"] = issues
        partial = self.check()
        self.assertEqual(partial["result"], "partial_match")
        issues.update(blocked_sources=0, failed_sources=0)
        complete = self.check()
        summary = live.summarize([partial, complete])
        self.assertEqual(summary["partial_matches"], 1)
        self.assertEqual(summary["matched"], 1)
        self.assertEqual(summary["appeared_after_scripts"], 1)
        self.assertEqual(summary["planned"], 2)

    def test_published_reports_reproduce_their_summaries(self):
        for path in (live.ROOT / "docs/results/web-reads").glob("*.json"):
            with self.subTest(name=path.name):
                report = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(report["mode"], "public_js_read")
                self.assertEqual(report["plan_sha256"], live.PLAN_SHA256)
                for task, row in zip(live.plan(), report["cases"], strict=True):
                    for key in ("id", "group", "language"):
                        self.assertEqual(task[key], row[key])
                    self.assertTrue(row.keys().isdisjoint({"texts", "url", "title", "html"}))
                self.assertEqual(live.summarize(report["cases"]), report["summary"])

    @patch.object(live, "command")
    def test_timeout_and_unexpected_outputs_never_get_credit(self, command):
        command.side_effect = subprocess.TimeoutExpired("test", 1)
        self.assertEqual(live.run_one(None, self.row)["result"], "worker_timeout")
        command.side_effect = None
        command.return_value = subprocess.CompletedProcess([], 0, stdout=b"{}")
        self.assertEqual(live.run_one(None, self.row)["result"], "invalid_report")
        command.return_value = subprocess.CompletedProcess(
            [], 1, stderr=b'{"diagnostic":{"stage":"request","hint":"secret"}}')
        result = live.run_one(None, self.row)
        self.assertEqual(result["result"], "access_request")
        self.assertNotIn("secret", json.dumps(result))

    @patch.object(live.subprocess, "run")
    def test_mandatory_isolation_and_bounded_argv(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(self.report))
        self.assertEqual(live.run_one(Path("/tmp/test"), self.row)["result"], "matched")
        args, kwargs = run.call_args
        argv = args[0]
        self.assertIn(str(live.SANDBOX), argv)
        self.assertIn("--https-only", argv)
        self.assertNotIn("--allow-private-network", argv)
        self.assertEqual(argv[argv.index("--max-depth") + 1], "0")
        self.assertEqual(argv[argv.index("--max-subrequests") + 1], "8")
        self.assertEqual(set(kwargs["env"]), {"LANG", "TOKIO_WORKER_THREADS"})
        self.assertEqual(kwargs["timeout"], 80)


if __name__ == "__main__":
    unittest.main()
