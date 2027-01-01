"""Offline fixture, protocol and evidence checks for the local date comparison."""

from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_date_reads as reads
import check_locale_matrix as matrix


ORIGIN = "http://127.0.0.1:12345"
PAGE = {"url": ORIGIN + "/index.html"}
BUTTON = "Show London time"
WAIT = {"texts": [BUTTON, "Wait"]}
READY = {"texts": [BUTTON, "2026-07-01T07:25:00.000Z"]}
LOCAL = {"texts": [BUTTON, "01/07/2026, 08:25"]}


def results():
    def rows(version, fixed):
        checks = {}
        for name in ("utc", "new_york", "tokyo", "london", "weekday"):
            passed = fixed or name == "utc"
            row = checks[name] = dict(phase="complete", passed=passed, requests=2, version=version,
                                      observations=3 if name == "london" else 2)
            if not passed:
                row.update(phase="click" if name == "london" else "scripted", error="unavailable")
        return checks

    before = reads.report(dict(dashdom="a"*64, chrome="b"*64),
                          dict(dashdom=rows("2.1.1", False), chrome=rows("159.0.0.0", True)))
    after = reads.report(dict(dashdom="c"*64), dict(dashdom=rows("2.1.1", True)))
    return before, after


class DateReads(unittest.TestCase):
    def test_five_distinct_answers_absent_from_original_markup(self):
        answers = {name: list(steps.values())[-1][-1] for name, steps in reads.EXPECTED.items()}
        self.assertEqual(answers, {"utc": READY["texts"][-1], "new_york": "01:59 → 03:00",
                                   "tokyo": "2026/07/01 16:25", "london": LOCAL["texts"][-1],
                                   "weekday": "2026/7/1(水) 5:05:09"})
        for name, page in reads.PAGES.items():
            for answer in (*answers.values(), "01:59", "03:00"):
                self.assertNotIn(answer.encode(), page)
            self.assertEqual(reads.EXPECTED[name]["static"], WAIT["texts"] if name == "london" else ["Wait"])
            self.assertNotIn(b".click()", page)
        self.assertNotIn(b"Intl.", reads.PAGES["utc"])
        self.assertIn(b"formatToParts", reads.PAGES["new_york"])
        self.assertIn(b'Intl.DateTimeFormat("ja-JP"', reads.PAGES["weekday"])
        self.assertNotIn(b"new Intl.", reads.PAGES["weekday"])
        self.assertEqual(reads.EXPECTED["london"]["scripted"], READY["texts"])

    def test_offline_verification_accepts_dashdom_only_rerun_and_checks_counts(self):
        before, after = results()
        self.assertEqual(before["passed_tasks"], {"chrome": 5, "dashdom": 1})
        self.assertEqual(after["passed_tasks"], {"dashdom": 5})
        with (patch.object(sys, "argv", ["check_date_reads.py", "--verify", "a.json", "b.json"]),
              patch.object(Path, "read_bytes", side_effect=[json.dumps(v).encode() for v in (before, after)]),
              patch.object(reads, "evaluate") as run, redirect_stdout(StringIO())):
            self.assertEqual(reads.main(), 0)
            run.assert_not_called()

    def test_full_controls_require_all_engines_and_matching_versions(self):
        before, after = results()
        with self.assertRaises(ValueError):
            reads.verify(before, after, all_browsers=True)
        after["binary_sha256"]["chrome"] = before["binary_sha256"]["chrome"]
        for trial in (before, after):
            for name in ("chrome", "edge", "firefox", "webkit"):
                trial["checks"][name] = deepcopy(before["checks"]["chrome"])
                trial["passed_tasks"][name] = 5
        reads.verify(before, after, all_browsers=True)
        for row in after["checks"]["chrome"].values():
            row["version"] = "159.0.0.1"
        with self.assertRaises(ValueError):
            reads.verify(before, after)
        after["checks"]["chrome"] = before["checks"]["chrome"]
        del after["checks"]["webkit"], after["passed_tasks"]["webkit"]
        with self.assertRaises(ValueError):
            reads.verify(before, after)

    def test_reject_inconsistent_or_unobserved_results(self):
        for index, field, value in (
            (0, "checks.chrome.new_york.passed", False), (0, "checks.dashdom.utc.passed", False),
            (0, "checks.dashdom.weekday.error", "adapter"), (0, "checks.dashdom.london.phase", "scripted"),
            (1, "checks.dashdom.tokyo.passed", 1), (1, "checks.dashdom.london.requests", 3),
            (1, "checks.dashdom.london.observations", 2), (1, "checks.dashdom.weekday.version", "2.1.9"),
            (1, "page_sha256.london", "d"*64), (1, "expected_sha256", "d"*64),
            (0, "binary_sha256.chrome", "a"*64), (1, "binary_sha256.dashdom", "a"*64),
            (0, "binary_sha256.dashdom", "invalid"), (0, "passed_tasks.dashdom", 5),
            (1, "public_corpus_credit", False), (1, "private", "unredacted"),
        ):
            pair = results()
            parent = pair[index]
            *fields, key = field.split(".")
            for item in fields:
                parent = parent[item]
            parent[key] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                reads.verify(*pair)

    def test_extra_requests_adapter_errors_and_missing_observations_fail(self):
        for trace in (["index.html"], ["index.html", None], ["index.html"]*3):
            with patch.object(reads, "fixture", return_value=nullcontext((ORIGIN, trace))):
                row = reads.evaluate(lambda *_: True)["tokyo"]
            self.assertEqual(row, dict(phase="requests", passed=False, requests=len(trace), observations=0))
        with patch.object(reads, "fixture", return_value=nullcontext((ORIGIN, ["index.html"]*2))):
            self.assertFalse(reads.evaluate(lambda *_: True)["new_york"]["passed"])
            row = reads.evaluate(MagicMock(side_effect=RuntimeError("private")))["london"]
        self.assertEqual(row, dict(phase="startup", passed=False, error="adapter", requests=2, observations=0))

    def test_reference_requires_named_click_on_same_document_and_blocks_remote_requests(self):
        for failed, answer, expected in ((False, LOCAL, True), (False, READY, False), (True, LOCAL, False)):
            browser = MagicMock()
            tab = browser.new_context.return_value.__enter__.return_value.new_page.return_value
            tab.goto.return_value.status = 200
            tab.url = PAGE["url"]
            if failed:
                tab.on.side_effect = lambda _, callback: callback("private")
            tab.locator.return_value.all_text_contents.side_effect = [
                WAIT["texts"], READY["texts"], answer["texts"]]
            row = {"observations": 0}
            self.assertIs(reads.reference(browser, ORIGIN, reads.EXPECTED["london"], row), expected)
            self.assertEqual(row["observations"], 3)
            self.assertEqual(tab.goto.call_count, 2)
            tab.get_by_role.assert_called_once_with("button", name=BUTTON, exact=True)
            tab.get_by_role.return_value.click.assert_called_once_with()
            self.assertEqual([c.kwargs["java_script_enabled"] for c in browser.new_context.call_args_list],
                             [False, True])
            intercept = browser.new_context.return_value.__enter__.return_value.route.call_args.args[1]
            route = MagicMock()
            route.request.method, route.request.url = "GET", "https://example.invalid/"
            intercept(route)
            route.abort.assert_called_once_with()


class LocaleMatrix(unittest.TestCase):
    def setUp(self):
        self.trial = matrix.report(
            dict(dashdom="2.1.1", node="24.22.3", icu="78.3", cldr="48.0"),
            dict(dashdom="a"*64, node="b"*64), dict(dashdom=matrix.REFERENCE, node=matrix.REFERENCE),
            {"exact": 2688}, {}, 112)

    def test_offline_verification_checks_optional_binary_without_launching_engines(self):
        self.assertEqual(len(set(self.trial["locales"])), 28)
        self.assertEqual(len(self.trial["instants"]), 3)
        self.assertEqual(self.trial["formats"], 32)
        matrix.verify(self.trial)
        with (patch.object(sys, "argv", ["check_locale_matrix.py", "--verify", "trial.json", "--binary", "app"]),
              patch.object(Path, "read_bytes", return_value=json.dumps(self.trial).encode()),
              patch.object(matrix, "digest", return_value="a"*64) as digest,
              patch.object(matrix, "compare") as run, redirect_stdout(StringIO())):
            self.assertEqual(matrix.main(), 0)
            digest.assert_called_once_with(Path("app"))
            run.assert_not_called()
            digest.return_value = "c"*64
            with self.assertRaises(ValueError):
                matrix.verify(self.trial, Path("app"))

    def test_reject_tampered_results_counts_inputs_or_unredacted_fields(self):
        for field, value in (
            ("result_sha256.dashdom", "c"*64), ("result_sha256.node", "c"*64),
            ("result_sha256", dict(dashdom="c"*64, node="c"*64)),
            ("binary_sha256.node", "a"*64), ("binary_sha256.dashdom", "invalid"),
            ("input_sha256", "d"*64), ("versions.icu", "unknown"), ("versions.node", "24"),
            ("locales", self.trial["locales"][:-1]), ("instants", list(reversed(self.trial["instants"]))),
            ("time_zone", "Asia/Tokyo"), ("formats", 31), ("cases", 2687), ("pages", 111),
            ("requests", 113), ("outcomes", {"exact": 2687, "parts_only": 1}),
            ("failures_by_locale", {"en-US": {"format_only": {"default": [0]}}}),
            ("passed", 1), ("public_corpus_credit", False), ("raw", "unredacted"),
        ):
            trial = deepcopy(self.trial)
            parent = trial
            *fields, key = field.split(".")
            for item in fields:
                parent = parent[item]
            parent[key] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                matrix.verify(trial)

    def test_format_and_parts_whitespace_are_compared_independently(self):
        narrow = [{"type": "literal", "value": "\u202f"}]
        space = [{"type": "literal", "value": " "}]
        expected = [" ", narrow]
        for row, category in ((expected, "exact"), ([" ", space], "parts_only"),
                              (["\u202f", narrow], "format_only"), (["\u202f", space], "both"),
                              (None, "exception"), ("mcp", "mcp")):
            self.assertEqual(matrix.category(row, expected), category)


class NativeDate(unittest.IsolatedAsyncioTestCase):
    async def test_capture_iso_then_local_time_with_no_renavigation(self):
        for replies, passed, observations in (
            ([PAGE, LOCAL], False, 1),
            ([PAGE, WAIT, PAGE, LOCAL], False, 2),
            ([PAGE, WAIT, PAGE, READY, {"url": ORIGIN + "/elsewhere"}], False, 2),
            ([PAGE, WAIT, PAGE, READY, PAGE, None], False, 2),
            ([PAGE, WAIT, PAGE, READY, PAGE, READY], False, 3),
            ([PAGE, WAIT, PAGE, READY, PAGE, LOCAL], True, 3),
        ):
            with (patch.object(reads.asyncio, "create_subprocess_exec", new_callable=AsyncMock),
                  patch.object(reads, "Worker") as start, patch.object(reads, "call", new_callable=AsyncMock) as call):
                worker = start.return_value
                worker.handshake = AsyncMock(return_value="2.1.1")
                worker.close = AsyncMock(return_value=True)
                call.side_effect = replies
                row = {"observations": 0}
                self.assertIs(await reads.native("binary", ORIGIN, reads.EXPECTED["london"], row), passed)
                self.assertEqual(row["observations"], observations)
                worker.close.assert_awaited_once()
                if passed:
                    self.assertFalse(call.await_args_list[0].kwargs["javascript"])
                    self.assertTrue(call.await_args_list[2].kwargs["javascript"])
                    click = call.await_args_list[4]
                    self.assertEqual(click.args[1], "dashdom_click")
                    self.assertEqual(click.kwargs["target"], {"role": "button", "name": BUTTON})


if __name__ == "__main__":
    unittest.main()
