"""Offline checks for the Lit MCP and Chrome scoring rules."""

from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_lit as lit


ORIGIN = "http://127.0.0.1:12345"
TRACE = [lit.INDEX, lit.INDEX, lit.SCRIPT]
URL = ORIGIN + "/" + lit.INDEX
PAGE = dict(url=URL)
WAIT = dict(texts=["Wait"])
RENDER = dict(texts=["G24 on platform 3"])
READY = dict(texts=["Add seat", "G24 seats: 1"])
ANSWER = dict(texts=["Add seat", "G24 seats: 2"])


class LitTests(unittest.TestCase):
    def pair(self):
        def checks(version, passed):
            return {name: dict(phase="complete" if passed else "scripted", passed=passed,
                               version=version, requests=3) for name in ("render", "click")}

        before = dict(mode="lit_html_loopback", public_corpus_credit=0, **lit.source_pins(),
                      binary_sha256=dict(dashdom="a"*64, chrome="b"*64), passed=False,
                      checks=dict(dashdom=checks("2.1.1", False), chrome=checks("159.0.0.0", True)))
        after = deepcopy(before)
        after["binary_sha256"]["dashdom"] = "c"*64
        after["passed"] = True
        after["checks"]["dashdom"] = checks("2.1.2", True)
        return before, after

    def test_declarative_checks_bind_script_off_and_click_to_the_same_shadow_page(self):
        directory = Path(__file__).resolve().parents[1] / "docs/results/declarative-shadow"
        before, after = (json.loads((directory / f"lit-{stage}.json").read_bytes())
                         for stage in ("before", "after"))
        lit.verify(before, after, declarative=True)
        with self.assertRaises(ValueError):
            lit.verify(before, after)
        with self.assertRaises(ValueError):
            lit.verify(*self.pair(), declarative=True)
        self.assertEqual(lit.EXPECTED["upgrade"], {
            "static": ["Add seat", "Wait"], "scripted": READY["texts"], "click": ANSWER["texts"]})
        page = lit.SHADOW_PAGES["upgrade"]
        self.assertIn(b'<template shadowrootmode="open">', page)
        self.assertNotIn(b'G24 seats: 2', page)
        after["checks"]["dashdom"]["upgrade"]["phase"] = "scripted"
        with self.assertRaises(ValueError):
            lit.verify(before, after, declarative=True)

    def test_offline_verify_needs_only_saved_reports(self):
        before, after = self.pair()
        lit.verify(before, after)
        del after["checks"]["chrome"], after["binary_sha256"]["chrome"]
        reports = [json.dumps(report).encode() for report in (before, after)]
        with (patch.object(sys, "argv", ["check_lit.py", "--verify", "before.json", "after.json"]),
              patch.object(Path, "read_bytes", side_effect=reports),
              patch.object(lit, "runtime") as archive, patch.object(lit, "evaluate") as execute,
              redirect_stdout(StringIO())):
            self.assertEqual(lit.main(), 0)
            archive.assert_not_called()
            execute.assert_not_called()
        del before["checks"]["chrome"], before["binary_sha256"]["chrome"]
        with self.assertRaises(ValueError):
            lit.verify(before, after)

    def test_verify_rejects_mismatched_sources_binaries_or_claims(self):
        for side, path, value in (
            (0, "runtime_sha256", "d"*64), (0, "archives_sha256", {}), (1, "page_sha256.click", "e"*64),
            (1, "binary_sha256.dashdom", "a"*64), (1, "binary_sha256.chrome", "d"*64),
            (1, "binary_sha256.dashdom", "invalid"), (1, "public_corpus_credit", False),
            (0, "checks.dashdom.click.phase", "click"), (1, "checks.dashdom.click.passed", False),
            (1, "checks.chrome.render.version", "159.0.0.1"), (0, "checks.chrome.click.requests", 4),
            (1, "passed", 1), (0, "private", "unredacted"),
        ):
            reports = self.pair()
            parent = reports[side]
            *parts, key = path.split(".")
            for name in parts:
                parent = parent[name]
            parent[key] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                lit.verify(*reports)

    def test_archive_verified_before_extraction_and_answers_not_in_html(self):
        with patch.object(Path, "read_bytes", return_value=b"changed"), patch.object(lit.tarfile, "open") as unpack:
            with self.assertRaisesRegex(ValueError, "original lit-html"):
                lit.runtime(Path("archives"))
            unpack.assert_not_called()
        for page in lit.PAGES.values():
            self.assertIn(b"<output>Wait</output>", page)
            for state in (RENDER, READY, ANSWER):
                self.assertNotIn(state["texts"][-1].encode(), page)
        self.assertIn(b"@click=", lit.PAGES["click"])
        self.assertNotIn(b".click()", lit.PAGES["click"])

    def test_request_budget_and_redacted_failures(self):
        for trace in (TRACE[:-1], TRACE[::-1], TRACE + [lit.SCRIPT], TRACE + [None]):
            with patch.object(lit, "fixture", return_value=nullcontext((ORIGIN, trace))):
                checks = lit.evaluate(b"script", lambda *_: True)
            for row in checks.values():
                self.assertEqual(row, dict(phase="requests", passed=False, requests=len(trace)))
        with patch.object(lit, "fixture", return_value=nullcontext((ORIGIN, TRACE))):
            checks = lit.evaluate(b"script", MagicMock(side_effect=ValueError("private details")))
        for row in checks.values():
            self.assertEqual(row, dict(phase="startup", error="adapter", passed=False, requests=3))

    def trial(self, replies, success, clean=True):
        output = StringIO()
        with (redirect_stdout(output), patch.object(sys, "argv", ["check_lit.py", __file__, "."]),
              patch.object(lit, "runtime", return_value=b"script"),
              patch.object(lit, "fixture", return_value=nullcontext((ORIGIN, TRACE))),
              patch.object(lit.asyncio, "create_subprocess_exec", new_callable=AsyncMock),
              patch.object(lit, "Worker") as start, patch.object(lit, "call", new_callable=AsyncMock) as call):
            worker = start.return_value
            worker.handshake = AsyncMock(return_value="2.1.1")
            worker.close = AsyncMock(return_value=clean)
            call.side_effect = [PAGE, WAIT, PAGE, RENDER] + replies
            self.assertEqual(lit.main(), 0 if success else 1)
        self.assertEqual(worker.close.await_count, 2)
        report = json.loads(output.getvalue())
        self.assertIs(report["passed"], success)
        self.assertEqual(report["mode"], "lit_html_loopback")
        self.assertEqual(report["public_corpus_credit"], 0)
        self.assertEqual(report["page_sha256"], {k: sha256(v).hexdigest() for k, v in lit.PAGES.items()})
        self.assertEqual(report["binary_sha256"], {"dashdom": lit.digest(Path(__file__))})
        self.assertEqual(report["archives_sha256"], {"3.3.3": lit.ARCHIVE})
        self.assertEqual(report["runtime_sha256"], lit.RUNTIME)
        self.assertNotRegex(output.getvalue(), "127[.]0[.]0[.]1|G24|Add seat")
        checks = report["checks"]["dashdom"]
        self.assertIs(checks["render"]["passed"], clean)
        self.assertIs(checks["click"]["passed"], success)
        return checks["click"], call.await_args_list

    def test_mcp_requires_static_control_initial_state_and_exact_answer(self):
        for phase, replies in (
            ("static", [PAGE, ANSWER]),
            ("scripted", [PAGE, WAIT, PAGE, ANSWER]),
            ("click", [PAGE, WAIT, PAGE, READY, None]),
            ("click", [PAGE, WAIT, PAGE, READY, PAGE, READY]),
            ("click", [PAGE, WAIT, PAGE, READY, dict(url=URL + "?redirect"), ANSWER]),
        ):
            with self.subTest(phase=phase):
                row, _ = self.trial(replies, False)
                self.assertEqual(row["phase"], phase)

    def test_mcp_issues_one_named_click_and_closes_both_workers(self):
        replies = [PAGE, WAIT, PAGE, READY, PAGE, ANSWER]
        row, calls = self.trial(replies, True)
        self.assertEqual(row, dict(phase="complete", passed=True, requests=3, version="2.1.1"))
        self.assertEqual(len(calls), 10)
        for i in (0, 4):
            self.assertEqual(calls[i].kwargs, dict(url=URL, javascript=False))
            self.assertEqual(calls[i+2].kwargs, dict(url=URL, javascript=True))
        self.assertEqual(calls[8].args[1], "dashdom_click")
        self.assertEqual(calls[8].kwargs["target"], {"role": "button", "name": "Add seat"})
        unclean, _ = self.trial(replies, False, clean=False)
        self.assertEqual(unclean["error"], "adapter")

    def test_chrome_requires_named_click_and_rejects_page_errors(self):
        for error, answer, expected in ((False, ANSWER, True), (True, ANSWER, False), (False, READY, False)):
            browser = MagicMock()
            page = browser.new_context.return_value.__enter__.return_value.new_page.return_value
            page.goto.return_value.status = 200
            page.url = URL
            if error:
                page.on.side_effect = lambda event, callback: callback("private details")
            page.locator.return_value.all_text_contents.side_effect = [
                WAIT["texts"], READY["texts"], answer["texts"]]
            self.assertIs(lit.reference(browser, ORIGIN, lit.EXPECTED["click"], {}), expected)
            page.get_by_role.assert_called_once_with("button", name="Add seat", exact=True)
            page.get_by_role.return_value.click.assert_called_once_with()
            self.assertEqual([c.kwargs["java_script_enabled"] for c in browser.new_context.call_args_list],
                             [False, True])


if __name__ == "__main__":
    unittest.main()
