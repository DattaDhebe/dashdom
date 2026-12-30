"""Offline tests for the independent script-count and module fixtures."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_limits as limits

ORIGIN = "http://127.0.0.1:5001"
ZERO = dict(blocked_sources=0, failed_sources=0, exceptions=0)


def response(test, limit, error=False, issues=None):
    page = dict(url=ORIGIN + limits.recovery.PAGE, status=200, control=dict(
        texts=["Wait"], initialized=not error, script_candidates=min(test["count"], limit + 1)))
    if issues is not None:
        page["script_issues"] = issues
    if error:
        page["error"] = "javascript"
    else:
        page["texts"] = [test["expected"]]
    stats = dict(subrequests=0, blocked_by_robots=0, over_budget=0)
    if limit != 64:
        stats["max_scripts"] = limit
    return dict(pages=[page], javascript=stats)


class Limits(unittest.TestCase):
    def test_order_and_digest(self):
        for count in (64, 80, 96, 97):
            test = limits.CASES[f"ordered_{count}"]
            self.assertEqual(test["html"].count("<script>"), count)
            self.assertEqual(test["html"].count('main.id = "done"'), 1)
            self.assertEqual(test["expected"].split(","), list(map(str, range(1, count + 1))))
            self.assertIn(f"steps.push({count});", test["html"].split("<script>")[-1])
        self.assertEqual(limits.CASES["module_after_await"]["html"].count('type="module"'), 2)
        digest = limits.suite_digest()
        with patch.dict(limits.CASES["ordered_64"], expected="wrong"):
            self.assertNotEqual(limits.suite_digest(), digest)

    @patch.object(limits.subprocess, "check_output")
    def test_flags_and_first_excess_candidate(self, command):
        test = limits.CASES["ordered_80"]
        for baseline, mode, limit, result in (
                (False, "strict", 64, "javascript"), (False, "recover", 96, "read"),
                (True, "strict", 64, "javascript"), (True, "recover", 64, "javascript")):
            profile = limits.profiles(baseline)[mode]
            report = response(test, limit, result == "javascript", ZERO if mode == "recover" else None)
            command.return_value = json.dumps(report).encode()
            self.assertEqual(limits.native("binary", ORIGIN, test, profile), result)
            args = command.call_args.args[0]
            self.assertEqual(args[1:6], ["--allow-private-network", "--allow-origin", ORIGIN,
                                        "crawl", ORIGIN + limits.recovery.PAGE])
            self.assertIn("--javascript", args)
            self.assertEqual(args[args.index("--max-subrequests") + 1], "0")
            self.assertEqual("--recover-scripts" in args, mode == "recover")
            self.assertEqual("--max-scripts" in args, limit == 96)
            if limit == 96:
                self.assertEqual(args[args.index("--max-scripts") + 1], "96")
                report["javascript"].pop("max_scripts")
                command.return_value = json.dumps(report).encode()
                self.assertEqual(limits.native("binary", ORIGIN, test, profile), "requests")
                report["javascript"]["max_scripts"] = limit
            report["pages"][0]["control"]["script_candidates"] = limit
            command.return_value = json.dumps(report).encode()
            self.assertEqual(limits.native("binary", ORIGIN, test, profile), "control")

    @patch.object(limits.subprocess, "check_output")
    def test_module_requires_exact_text_and_one_recovered_error(self, command):
        test = limits.CASES["module_after_await"]

        def observe(issues, **changes):
            report = response(test, 96, issues=issues)
            report["pages"][0].update(changes)
            command.return_value = json.dumps(report).encode()
            return limits.native("binary", ORIGIN, test, limits.profiles(False)["recover"])

        one = dict(ZERO, exceptions=1)
        self.assertEqual(observe(one), "read")
        self.assertEqual(observe(one, texts=["After await"]), "output")
        self.assertEqual(observe(one, detail=limits.PRIVATE), "redaction")
        for invalid in (None, ZERO, dict(ZERO, exceptions=True), dict(one, blocked_sources=1)):
            self.assertEqual(observe(invalid), "diagnostics")

    @patch.object(limits.subprocess, "check_output")
    def test_only_exact_script_failure_is_an_expected_refusal(self, command):
        test = limits.CASES["ordered_97"]
        profile = limits.profiles(False)["recover"]
        for changes, expected in (({}, "javascript"), (dict(texts=["Wait"]), "unexpected_failure"),
                                  (dict(error="timeout"), "unexpected_failure")):
            report = response(test, 96, True, ZERO)
            report["pages"][0].update(changes)
            command.return_value = json.dumps(report).encode()
            self.assertEqual(limits.native("binary", ORIGIN, test, profile), expected)

    @patch.object(limits.recovery, "fixture")
    def test_trace_and_opaque_adapter_failure(self, fixture):
        test = limits.CASES["ordered_64"]
        browser = SimpleNamespace(version="1.2.3")
        for paths in ([], [limits.recovery.PAGE] * 2, [limits.recovery.PAGE, "unexpected"]):
            fixture.return_value = nullcontext((ORIGIN, paths))
            self.assertEqual(limits.attempt(lambda *_: "pass", browser, test, True), "requests")
        fixture.return_value = nullcontext((ORIGIN, [limits.recovery.PAGE]))
        with patch.object(limits.recovery, "reference", side_effect=ValueError(limits.PRIVATE)):
            result = limits.reference(browser)
        self.assertFalse(result["passed"])
        self.assertEqual(result["cases"]["ordered_64"], {"static": "adapter", "scripted": "adapter"})
        self.assertNotIn(limits.PRIVATE, limits.compact(result))

    @patch.object(limits.subprocess, "check_output", return_value=b"dashdom 2.0.2")
    @patch.object(limits.recovery, "launch")
    @patch.object(limits, "attempt")
    def test_paths_request_their_browsers_and_use_both_controls(self, attempt, launch, _):
        def observe(reader, engine, test, profile):
            if reader is limits.native:
                return limits.expected(test, profile, False)
            self.assertIs(reader, limits.recovery.reference)
            return "pass" if profile else "output"

        attempt.side_effect = observe
        launch.return_value = nullcontext(SimpleNamespace(version="4.2"))
        module = SimpleNamespace(sync_playwright=lambda: nullcontext(None))
        output = StringIO()
        with patch.dict(sys.modules, {"playwright.sync_api": module}), redirect_stdout(output):
            status = limits.main(["--dashdom", __file__, "--chrome", "a", "--edge", "b",
                                  "--brave", "c", "--browser", "edge"])
        self.assertEqual(status, 1)
        report = json.loads(output.getvalue())
        self.assertEqual(launch.call_count, 3)
        self.assertEqual(set(report["engines"]), {"dashdom", "chrome", "edge", "brave"})
        self.assertFalse(report["verified_by_all"])
        for name in ("chrome", "edge", "brave"):
            self.assertEqual(report["engines"][name]["cases"]["ordered_97"],
                             {"static": "output", "scripted": "pass"})

    @patch.object(limits.subprocess, "check_output", return_value=b"dashdom 2.0.2")
    @patch.object(limits, "attempt")
    def test_reports_distinguish_successful_reads_from_policy_checks(self, attempt, _):
        def simulate(reader, engine, test, profile):
            if test["count"] > profile["max_scripts"] or test["exceptions"] and profile["max_scripts"] == 64:
                return "javascript"
            return "read"

        attempt.side_effect = simulate
        reports = []
        for flags, count in ((["--baseline"], 1), ([], 4)):
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(limits.main(["--dashdom", __file__, *flags]), 0)
            self.assertNotIn(ORIGIN, output.getvalue())
            self.assertNotIn(__file__, output.getvalue())
            self.assertNotIn(limits.PRIVATE, output.getvalue())
            report = json.loads(output.getvalue())
            self.assertEqual(report["public_corpus_credit"], 0)
            self.assertIsNone(report["verified_by_all"])
            native = report["engines"]["dashdom"]
            self.assertEqual(native["successful_reads"], {"strict": 1, "recover": count})
            self.assertEqual(native["expected"], native["cases"])
            self.assertTrue(native["passed"])
            reports.append(report)
        self.assertEqual(reports[0]["fixture_sha256"], reports[1]["fixture_sha256"])
        attempt.side_effect = None
        attempt.return_value = "read"
        self.assertFalse(limits.evaluate(None, "dashdom 2.0.2", False)["passed"])


if __name__ == "__main__":
    unittest.main()
