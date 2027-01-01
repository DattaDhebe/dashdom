"""Offline tests for jQuery readiness checks, with synthetic CLI and Chrome replies."""

from contextlib import nullcontext
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_jquery_ready as ready


ORIGIN = "http://127.0.0.1:12345"
PAGE = ready.recovery.PAGE
TRACE = [ready.recovery.ROBOTS, PAGE, ready.SCRIPT]
CONTROL = dict(texts=["Wait"], script_candidates=2, initialized=True)
ISSUES = dict(exceptions=1, blocked_sources=0, failed_sources=0)
BUDGET = dict(subrequests=1, blocked_by_robots=0, over_budget=0)


class JQueryReadyTests(unittest.TestCase):
    def test_published_callbacks_with_the_same_inputs(self):
        root = Path(__file__).resolve().parents[1] / "docs/results/jquery"
        previous = json.loads((root / "candidate.json").read_bytes())
        for name, fixed in (("ready-before", False), ("ready-after", True)):
            report = json.loads((root / f"{name}.json").read_bytes())
            hashes = previous["binary_sha256"].copy()
            if fixed:
                hashes["dashdom"] = "5e72ec36480f7dd50a4de9a7c7139688f00f7616ec6c539d641226c13fd80be6"
            self.assertEqual(report["binary_sha256"], hashes)
            self.assertEqual(report["archives_sha256"], ready.jq.ARCHIVES)
            self.assertEqual(report["page_sha256"], {
                key: ready.sha256(case["html"].encode()).hexdigest() for key, case in ready.CASES.items()
            })
            self.assertEqual(report["mode"], "jquery_ready_loopback")
            self.assertEqual((report["public_corpus_credit"], report["idle_ms"]), (0, 300))
            self.assertIs(report["passed"], fixed)
            for version in ready.jq.ARCHIVES:
                for case in ("healthy", "throwing"):
                    throwing = case == "throwing"
                    chrome = report["checks"]["chrome"][version][case]
                    self.assertEqual(chrome, {
                        "static": dict(result="absent", requests=1, exceptions=0, passed=True),
                        "scripted": dict(result="exact", requests=2, exceptions=int(throwing), passed=True)
                    })
                    native = report["checks"]["dashdom"][version][case]
                    recovered = fixed or not throwing
                    self.assertEqual(native, {
                        "strict": dict(result="javascript" if throwing else "exact",
                                       control=True, requests=3, passed=True),
                        "recover": dict(result="exact" if recovered else "javascript",
                                        control=True, requests=3, exceptions=int(fixed and throwing),
                                        passed=recovered)
                    })

    def test_callback_build_retains_client_results(self):
        root = Path(__file__).resolve().parents[1] / "docs/results/jquery"
        for name, field in (("legacy", "executable_sha256"), ("playwright", "binary_sha256")):
            original = json.loads((root / f"{name}.json").read_bytes())
            latest = json.loads((root / f"ready-{name}.json").read_bytes())
            for result, path in ((original, "ready-before"), (latest, "ready-after")):
                evidence = json.loads((root / f"{path}.json").read_bytes())
                self.assertEqual(result.pop(field), evidence["binary_sha256"]["dashdom"])
            self.assertEqual(original, latest)

    def native(self, case="throwing", mode="recover", *, trace=TRACE, stats=BUDGET, stderr=b"", **changes):
        page = dict(url=ORIGIN + PAGE, status=200, control=CONTROL, texts=["Route 24"])
        if mode == "recover":
            page["script_issues"] = dict(ISSUES, exceptions=int(case == "throwing"))
        page.update(changes)
        if page["texts"] is None:
            del page["texts"]
        data = json.dumps(dict(pages=[page], javascript=stats)).encode()
        reply = ready.subprocess.CompletedProcess([], 0, data, stderr)
        with (patch.object(ready.recovery, "fixture", return_value=nullcontext((ORIGIN, trace))),
              patch.object(ready.subprocess, "run", return_value=reply) as run):
            row = ready.attempt(ready.native, "dashdom", ready.CASES[case], mode)
        command = run.call_args.args[0]
        self.assertEqual("--recover-scripts" in command, mode == "recover")
        self.assertIn("--compare-static", command)
        self.assertEqual(command[command.index("--allow-origin") + 1], ORIGIN)
        return row

    def test_only_throwing_strict_mode_expects_a_script_failure(self):
        for case in ("healthy", "throwing"):
            for mode in ("strict", "recover"):
                with self.subTest(case=case, mode=mode):
                    strict_failure = (case, mode) == ("throwing", "strict")
                    exact = self.native(case, mode)
                    self.assertEqual(exact["result"], "exact")
                    self.assertIs(exact["passed"], not strict_failure)
                    self.assertTrue(exact["control"])
                    self.assertEqual(exact["requests"], 3)
                    failed = self.native(case, mode, error="javascript", texts=None)
                    self.assertIs(failed["passed"], strict_failure)
                    self.assertFalse(self.native(case, mode, error="javascript")["passed"])
        self.assertFalse(self.native(mode="strict", error="timeout", texts=None)["passed"])
        self.assertFalse(self.native(mode="strict", error="javascript", texts=None, script_issues=ISSUES)["passed"])

    def test_control_and_final_answer_must_be_exact(self):
        for change in (dict(control=dict(CONTROL, texts=["Route 24"])),
                       dict(control=dict(CONTROL, script_candidates=1)),
                       dict(control=dict(CONTROL, initialized=False)),
                       dict(url=ORIGIN + "/elsewhere"), dict(status=404), dict(texts=None),
                       dict(texts=["Route 24 delayed"]), dict(texts=["Route 24", "Route 24"])):
            with self.subTest(change=change):
                self.assertFalse(self.native(**change)["passed"])

    def test_wrong_exception_counts_and_other_issues_are_not_recovery(self):
        self.assertEqual(self.native()["exceptions"], 1)
        self.assertFalse(self.native("healthy", script_issues=ISSUES)["passed"])
        for changes in (dict(exceptions=0), dict(exceptions=2), dict(exceptions=True), dict(exceptions=65),
                        dict(exceptions=-1), dict(blocked_sources=1), dict(failed_sources=1)):
            with self.subTest(changes=changes):
                self.assertEqual(self.native(script_issues=dict(ISSUES, **changes))["result"], "diagnostics")

    def test_request_trace_and_worker_counters_must_agree(self):
        for trace in (TRACE[:-1], TRACE[::-1], TRACE + [ready.SCRIPT], TRACE + ["unexpected"]):
            self.assertEqual(self.native(trace=trace)["result"], "requests")
        for changes in (dict(subrequests=0), dict(subrequests=2), dict(blocked_by_robots=1), dict(over_budget=1)):
            self.assertEqual(self.native(stats=dict(BUDGET, **changes))["result"], "request_budget")

    def test_report_retains_only_bounded_diagnostics(self):
        for change, expected in ((dict(stderr=ready.PRIVATE.encode()), "redaction"),
                                 (dict(title=ready.PRIVATE), "redaction"),
                                 (dict(script_issues=None), "adapter"),
                                 (dict(texts=["sensitive body"]), "output")):
            row = self.native(**change)
            self.assertEqual(row["result"], expected)
            self.assertFalse(row["passed"])
            self.assertNotRegex(json.dumps(row), r"private callback detail|sensitive body|127\.0\.0\.1|index\.html")

    def chrome(self, mode, texts, errors=()):
        browser = MagicMock()
        page = browser.new_context.return_value.__enter__.return_value.new_page.return_value
        page.url = ORIGIN + PAGE
        page.goto.return_value.status = 200
        page.locator.return_value.all_text_contents.return_value = texts
        page.on.side_effect = lambda name, callback: [callback(error) for error in errors]
        trace = [PAGE] if mode == "static" else [PAGE, ready.SCRIPT]
        with patch.object(ready.recovery, "fixture", return_value=nullcontext((ORIGIN, trace))):
            row = ready.attempt(ready.reference, browser, ready.CASES["throwing"], mode)
        self.assertIs(browser.new_context.call_args.kwargs["java_script_enabled"], mode == "scripted")
        return row

    def test_chrome_requires_absent_control_and_one_specific_exception(self):
        expected = SimpleNamespace(name="TypeError", message=ready.PRIVATE)
        other = SimpleNamespace(name="TypeError", message="unrelated error")
        self.assertTrue(self.chrome("static", ["Wait"])["passed"])
        self.assertFalse(self.chrome("static", ["Route 24"])["passed"])
        self.assertTrue(self.chrome("scripted", ["Route 24"], [expected])["passed"])
        for errors in ([], [other], [expected, expected]):
            row = self.chrome("scripted", ["Route 24"], errors)
            self.assertEqual(row["result"], "diagnostics")
            self.assertNotRegex(json.dumps(row), "private callback detail|unrelated error")


if __name__ == "__main__":
    unittest.main()
