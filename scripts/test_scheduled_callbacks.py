"""Offline scoring checks for the scheduled callback loopback fixtures."""

from contextlib import nullcontext
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_scheduled_callbacks as scheduled


ORIGIN = "http://127.0.0.1:12345"
PAGE = scheduled.recovery.PAGE
TRACE = [scheduled.recovery.ROBOTS, PAGE]
CONTROL = dict(texts=["Wait"], script_candidates=1, initialized=True)
BUDGET = dict(subrequests=0, blocked_by_robots=0, over_budget=0)
ISSUES = dict(exceptions=1, blocked_sources=0, failed_sources=0)


class ScheduledCallbackTests(unittest.TestCase):
    def test_answer_requires_scripting(self):
        self.assertEqual(set(scheduled.CASES), {"interval", "frames", "timetable", "throwing"})
        for name, test in scheduled.CASES.items():
            self.assertNotIn(scheduled.ANSWER, test["html"])
            self.assertIn("<main>Wait</main>", test["html"])
            self.assertIn("performance.now()", test["html"])
            self.assertEqual("setInterval(" in test["html"], name != "frames")
            self.assertEqual("cancelAnimationFrame(" in test["html"], name != "interval")
            self.assertEqual(scheduled.PRIVATE in test["html"], name == "throwing")

    def native(self, name="throwing", mode="recover", *, trace=TRACE, stats=BUDGET, stderr=b"", **changes):
        page = dict(url=ORIGIN + PAGE, status=200, control=CONTROL)
        if mode == "strict" and name == "throwing":
            page["error"] = "javascript"
        else:
            page["texts"] = [scheduled.ANSWER]
        if mode == "recover":
            page["script_issues"] = dict(ISSUES, exceptions=int(name == "throwing"))
        page.update(changes)
        stdout = json.dumps(dict(pages=[page], javascript=stats)).encode()
        proc = SimpleNamespace(returncode=0, stdout=stdout, stderr=stderr)
        with patch.object(scheduled.recovery, "fixture", return_value=nullcontext((ORIGIN, trace))), \
             patch.object(scheduled.subprocess, "run", return_value=proc) as run:
            row = scheduled.attempt(scheduled.native, "test-binary", scheduled.CASES[name], mode)
        cmd = run.call_args.args[0]
        self.assertEqual("--recover-scripts" in cmd, mode == "recover")
        self.assertIn("--compare-static", cmd)
        self.assertEqual(cmd[cmd.index("--allow-origin") + 1], ORIGIN)
        self.assertEqual(cmd[cmd.index("--max-subrequests") + 1], "0")
        return row

    def test_only_throwing_strict_expects_javascript_failure(self):
        for name in scheduled.CASES:
            strict = self.native(name, "strict")
            self.assertEqual(strict, dict(control=True, requests=2, passed=True,
                                         result="javascript" if name == "throwing" else "exact"))
            self.assertEqual(self.native(name), dict(control=True, requests=2, passed=True,
                                                     result="exact", exceptions=int(name == "throwing")))
        for changes in (dict(error="timeout"), dict(error=None, texts=[scheduled.ANSWER]),
                        dict(texts=[]), dict(script_issues=ISSUES)):
            self.assertFalse(self.native(mode="strict", **changes)["passed"])
        self.assertFalse(self.native(error="javascript")["passed"])

    def test_same_response_control_and_complete_answer(self):
        for changes in (dict(texts=[scheduled.ANSWER]), dict(initialized=False), dict(script_candidates=0)):
            for mode in ("strict", "recover"):
                self.assertEqual(self.native(mode=mode, control=dict(CONTROL, **changes))["result"], "control")
        for texts in (["Wait"], ["Checked 2 departures"], [scheduled.ANSWER, "extra"], ["Stale update"]):
            self.assertEqual(self.native(texts=texts)["result"], "output")
        for reason in ("interval", "clock", "frames"):
            self.assertEqual(self.native(texts=["Missing " + reason])["result"], "missing_" + reason)

    def test_one_bounded_exception_without_source_failures(self):
        for changes in (dict(exceptions=0), dict(exceptions=2), dict(exceptions=True), dict(exceptions=65),
                        dict(exceptions=-1), dict(blocked_sources=1), dict(failed_sources=1)):
            self.assertEqual(self.native(script_issues=dict(ISSUES, **changes))["result"], "diagnostics")
        self.assertFalse(self.native("interval", script_issues=ISSUES)["passed"])

    def test_loopback_trace_and_budget(self):
        for trace in (TRACE[::-1], TRACE[:1], TRACE + [PAGE], TRACE + ["unexpected"]):
            self.assertEqual(self.native(trace=trace)["result"], "requests")
        for field in BUDGET:
            self.assertEqual(self.native(stats=dict(BUDGET, **{field: 1}))["result"], "request_budget")
        for changes in (dict(url=ORIGIN + "/redirect"), dict(status=404)):
            self.assertEqual(self.native(**changes)["result"], "navigation")

    def test_rejects_private_detail_and_redacts_unexpected_output(self):
        for changes, result in ((dict(stderr=scheduled.PRIVATE.encode()), "redaction"),
                                (dict(title=scheduled.PRIVATE), "redaction"),
                                (dict(texts=["private body"]), "output"),
                                (dict(script_issues=None), "adapter")):
            row = self.native(**changes)
            self.assertEqual(row["result"], result)
            self.assertNotRegex(json.dumps(row), "private|127[.]0[.]0[.]1|index[.]html")

    def reference(self, mode, texts, errors=(), trace=(PAGE,)):
        browser = MagicMock()
        page = browser.new_context.return_value.__enter__.return_value.new_page.return_value
        page.goto.return_value.status = 200
        page.url = ORIGIN + PAGE
        page.locator.return_value.all_text_contents.return_value = texts
        page.on.side_effect = lambda event, callback: [callback(error) for error in errors]
        with patch.object(scheduled.recovery, "fixture", return_value=nullcontext((ORIGIN, list(trace)))):
            row = scheduled.attempt(scheduled.reference, browser, scheduled.CASES["throwing"], mode)
        self.assertIs(browser.new_context.call_args.kwargs["java_script_enabled"], mode == "scripted")
        return row

    def test_reference_requires_matching_error_and_static_control(self):
        expected = SimpleNamespace(name="TypeError", message=scheduled.PRIVATE)
        other = SimpleNamespace(name="TypeError", message="unrelated error")
        answer = [scheduled.ANSWER]
        self.assertTrue(self.reference("static", ["Wait"])["passed"])
        self.assertFalse(self.reference("static", answer)["passed"])
        self.assertTrue(self.reference("scripted", answer, [expected])["passed"])
        self.assertFalse(self.reference("scripted", ["Wait"], [expected])["passed"])
        self.assertFalse(self.reference("scripted", answer, [expected], TRACE)["passed"])
        for errors in ([], [other], [expected, expected]):
            row = self.reference("scripted", answer, errors)
            self.assertEqual(row["result"], "diagnostics")
            self.assertNotRegex(json.dumps(row), "private|unrelated")


if __name__ == "__main__":
    unittest.main()
