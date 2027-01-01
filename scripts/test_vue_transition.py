"""Offline checks for the Vue transition fixture and its scoring rules."""

from contextlib import nullcontext
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_vue_transition as vue


ORIGIN = "http://127.0.0.1:12345"
PAGE = vue.recovery.PAGE
TRACE = [vue.recovery.ROBOTS, PAGE, vue.SCRIPT]
CONTROL = dict(texts=["Wait"], initialized=True, script_candidates=2)
ISSUES = dict(exceptions=0, blocked_sources=0, failed_sources=0)
BUDGET = dict(subrequests=1, blocked_by_robots=0, over_budget=0)


class VueTransitionTests(unittest.TestCase):
    def test_paired_inputs_and_original_archive(self):
        markup = vue.CASES["transition"]["html"]
        self.assertNotIn(vue.ANSWER, markup)
        self.assertNotIn("requestAnimationFrame", markup)  # Only the runtime schedules frames.
        self.assertIn("clearTimeout(stale)", markup)
        self.assertIn("onAfterEnter", markup)
        self.assertIn("const css = true;", markup)
        self.assertEqual(vue.CASES["control"]["html"], markup.replace("const css = true;", "const css = false;"))
        with patch.object(Path, "read_bytes", return_value=b"changed archive"):
            with self.assertRaisesRegex(ValueError, "original vue-3.5.13"):
                vue.runtime(Path("archives"))

    def native(self, mode="recover", trace=TRACE, stats=BUDGET, **changes):
        page = dict(url=ORIGIN + PAGE, status=200, control=CONTROL, texts=[vue.ANSWER])
        if mode == "recover":
            page["script_issues"] = ISSUES
        page.update(changes)
        if page["texts"] is None:
            del page["texts"]
        stdout = json.dumps(dict(pages=[page], javascript=stats)).encode()
        proc = SimpleNamespace(returncode=0, stdout=stdout)
        with patch.object(vue.recovery, "fixture", return_value=nullcontext((ORIGIN, trace))), \
             patch.object(vue.subprocess, "run", return_value=proc) as run:
            row = vue.attempt(vue.native, "binary", vue.CASES["transition"], mode)
        cmd = run.call_args.args[0]
        self.assertEqual("--recover-scripts" in cmd, mode == "recover")
        self.assertEqual(cmd[cmd.index("--allow-origin") + 1], ORIGIN)
        self.assertEqual(cmd[cmd.index("--max-subrequests") + 1], "1")
        return row

    def test_both_modes_need_the_exact_dynamic_answer(self):
        for mode in ("strict", "recover"):
            self.assertTrue(self.native(mode)["passed"])
            timeout = self.native(mode, error="timeout", texts=None)
            self.assertFalse(timeout["passed"])
            self.assertEqual(timeout["result"], "timeout")
            for texts in (["Wait"], ["Checking"], ["Outdated"], ["Incomplete"], [vue.ANSWER, "extra"]):
                self.assertEqual(self.native(mode, texts=texts)["result"], "output")
            for changes in (dict(texts=[vue.ANSWER]), dict(initialized=False), dict(script_candidates=1)):
                self.assertEqual(self.native(mode, control=dict(CONTROL, **changes))["result"], "control")

    def test_exact_request_trace_and_budget(self):
        for trace in (TRACE[::-1], TRACE[:-1], TRACE + [vue.SCRIPT], TRACE + ["unexpected"]):
            self.assertEqual(self.native(trace=trace)["result"], "requests")
        for key in BUDGET:
            self.assertEqual(self.native(stats=dict(BUDGET, **{key: 2}))["result"], "request_budget")
        self.assertEqual(self.native(url=ORIGIN + "/redirect")["result"], "navigation")

    def test_no_script_errors_or_raw_page_data(self):
        self.assertEqual(self.native("strict", script_issues=ISSUES)["result"], "diagnostics")
        for key in ISSUES:
            self.assertEqual(self.native(script_issues=dict(ISSUES, **{key: 1}))["result"], "diagnostics")
        row = self.native(texts=["private page data"], error="private error")
        self.assertFalse(row["passed"])
        self.assertNotRegex(json.dumps(row), "private|127[.]0[.]0[.]1")

    def reference(self, mode, texts, errors=()):
        browser = MagicMock()
        page = browser.new_context.return_value.__enter__.return_value.new_page.return_value
        page.goto.return_value.status = 200
        page.url = ORIGIN + PAGE
        page.locator.return_value.all_text_contents.return_value = texts
        page.on.side_effect = lambda event, callback: [callback(error) for error in errors]
        trace = [PAGE] if mode == "static" else [PAGE, vue.SCRIPT]
        with patch.object(vue.recovery, "fixture", return_value=nullcontext((ORIGIN, trace))):
            row = vue.attempt(vue.reference, browser, vue.CASES["transition"], mode)
        self.assertIs(browser.new_context.call_args.kwargs["java_script_enabled"], mode == "scripted")
        return row

    def test_chrome_needs_absent_static_answer_and_no_errors(self):
        self.assertTrue(self.reference("static", ["Wait"])["passed"])
        self.assertFalse(self.reference("static", [vue.ANSWER])["passed"])
        self.assertTrue(self.reference("scripted", [vue.ANSWER])["passed"])
        self.assertFalse(self.reference("scripted", ["Checking"])["passed"])
        row = self.reference("scripted", [vue.ANSWER], ["private error"])
        self.assertEqual(row["result"], "diagnostics")
        self.assertNotIn("private", json.dumps(row))


if __name__ == "__main__":
    unittest.main()
