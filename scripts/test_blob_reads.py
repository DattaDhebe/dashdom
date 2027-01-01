"""Offline checks for the binary read comparison. No browser installation required."""

from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_blob_reads as reads


ORIGIN = "http://127.0.0.1:12345"
PAGE = {"url": ORIGIN + "/"}
WAIT = {"texts": ["Preview ticket", "Wait"]}
READY = {"texts": ["Preview ticket", "Ready"]}
TICKET = {"texts": ["Preview ticket", "G24 / 東京 / 14"]}


def results():
    def rows(version, fixed):
        return {"text": dict(phase="complete", passed=True, requests=3, version=version),
                "binary": dict(phase="complete" if fixed else "scripted", passed=fixed,
                               requests=3, version=version),
                "preview": dict(phase="complete" if fixed else "click", passed=fixed,
                                requests=2, version=version)}

    before = reads.report(dict(dashdom="a"*64, chrome="b"*64),
                          dict(dashdom=rows("2.1.1", False), chrome=rows("159.0.0.0", True)))
    after = reads.report(dict(dashdom="c"*64), dict(dashdom=rows("2.1.2", True)))
    return before, after


class BlobReads(unittest.TestCase):
    def test_static_pages_omit_answers_and_binary_record_requires_raw_bytes(self):
        for name, steps in reads.EXPECTED.items():
            answer = list(steps.values())[-1][-1]
            self.assertNotIn(answer.encode(), reads.PAGES[name])
            self.assertNotIn(answer, steps["static"])
        self.assertNotIn(b".click()", reads.PAGES["preview"])
        raw = reads.DATA["binary"][2]
        self.assertEqual(raw[:5], bytes([255, 0, 16, 25, 7]))
        self.assertEqual(raw[5:-1].decode(), "京都 Express")
        self.assertEqual(sum(raw[:-1]) % 256, raw[-1])
        with self.assertRaises(UnicodeDecodeError):
            raw.decode()

    def test_complete_reference_set_cannot_hide_failed_or_missing_reads(self):
        before, after = results()
        with self.assertRaises(ValueError):
            reads.verify(before, after, all_browsers=True)
        after["binary_sha256"]["chrome"] = before["binary_sha256"]["chrome"]
        for name in ("chrome", *reads.EXTRA):
            after["checks"][name] = deepcopy(before["checks"]["chrome"])
        reads.verify(before, after, all_browsers=True)
        after["checks"]["webkit"]["preview"]["requests"] = 3
        with self.assertRaises(ValueError):
            reads.verify(before, after, all_browsers=True)
        del after["checks"]["webkit"]
        with self.assertRaises(ValueError):
            reads.verify(before, after)

    def test_offline_verification_with_or_without_second_chrome_run(self):
        before, after = results()
        with (patch.object(sys, "argv", ["check_blob_reads.py", "--verify", "a.json", "b.json"]),
              patch.object(Path, "read_bytes", side_effect=[json.dumps(v).encode() for v in (before, after)]),
              patch.object(reads, "evaluate") as run, redirect_stdout(StringIO())):
            self.assertEqual(reads.main(), 0)
            run.assert_not_called()
        for field in ("checks", "binary_sha256"):
            after[field]["chrome"] = deepcopy(before[field]["chrome"])
        reads.verify(before, after)
        after["binary_sha256"]["chrome"] = "d"*64
        with self.assertRaises(ValueError):
            reads.verify(before, after)

    def test_mismatched_reports_are_not_comparable(self):
        for index, field, value in (
            (0, "checks.chrome.binary.passed", False), (0, "checks.dashdom.text.passed", False),
            (1, "checks.dashdom.binary.passed", 1), (1, "checks.dashdom.preview.requests", 3),
            (0, "checks.dashdom.preview.phase", "scripted"), (1, "checks.dashdom.preview.version", "2.1.9"),
            (1, "page_sha256.preview", "d"*64), (1, "expected_sha256", "d"*64),
            (0, "feed_sha256", {}), (1, "binary_sha256.dashdom", "a"*64),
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

    def test_requests_require_exact_order_and_adapter_errors_are_redacted(self):
        for trace in (["/", "/"], ["/", "/board.bin", "/"], ["/", "/", "/board.bin", None]):
            with patch.object(reads, "fixture", return_value=nullcontext((ORIGIN, trace))):
                row = reads.evaluate(lambda *_: True)["binary"]
            self.assertEqual(row, dict(phase="requests", passed=False, requests=len(trace)))
        with patch.object(reads, "fixture", return_value=nullcontext((ORIGIN, ["/", "/"]))):
            row = reads.evaluate(MagicMock(side_effect=RuntimeError("private")))["preview"]
        self.assertEqual(row, dict(phase="startup", passed=False, error="adapter", requests=2))

    def test_chrome_requires_named_click_exact_result_and_no_page_errors(self):
        for failed, answer, expected in ((False, TICKET, True), (False, READY, False), (True, TICKET, False)):
            browser = MagicMock()
            tab = browser.new_context.return_value.__enter__.return_value.new_page.return_value
            tab.goto.return_value.status = 200
            tab.url = PAGE["url"]
            if failed:
                tab.on.side_effect = lambda _, callback: callback("private")
            tab.locator.return_value.all_text_contents.side_effect = [
                WAIT["texts"], READY["texts"], answer["texts"]]
            self.assertIs(reads.reference(browser, ORIGIN, reads.EXPECTED["preview"], {}), expected)
            tab.get_by_role.assert_called_once_with("button", name="Preview ticket", exact=True)
            tab.get_by_role.return_value.click.assert_called_once_with()
            self.assertEqual([c.kwargs["java_script_enabled"] for c in browser.new_context.call_args_list],
                             [False, True])


class NativePreview(unittest.IsolatedAsyncioTestCase):
    async def test_each_phase_and_cleanup(self):
        for replies, passed in (
            ([PAGE, TICKET], False),
            ([PAGE, WAIT, PAGE, TICKET], False),
            ([PAGE, WAIT, PAGE, READY, {"url": ORIGIN + "/elsewhere"}], False),
            ([PAGE, WAIT, PAGE, READY, PAGE, None], False),
            ([PAGE, WAIT, PAGE, READY, PAGE, PAGE, READY], False),
            ([PAGE, WAIT, PAGE, READY, PAGE, PAGE, TICKET], True),
        ):
            with (patch.object(reads.asyncio, "create_subprocess_exec", new_callable=AsyncMock),
                  patch.object(reads, "Worker") as start, patch.object(reads, "call", new_callable=AsyncMock) as call):
                worker = start.return_value
                worker.handshake = AsyncMock(return_value="2.1.1")
                worker.close = AsyncMock(return_value=True)
                call.side_effect = replies
                self.assertIs(await reads.native("binary", ORIGIN, reads.EXPECTED["preview"], {}), passed)
                worker.close.assert_awaited_once()
                if passed:
                    self.assertFalse(call.await_args_list[0].kwargs["javascript"])
                    self.assertTrue(call.await_args_list[2].kwargs["javascript"])
                    click = call.await_args_list[4]
                    self.assertEqual(click.args[1], "dashdom_click")
                    self.assertEqual(click.kwargs["target"], {"role": "button", "name": "Preview ticket"})


if __name__ == "__main__":
    unittest.main()
