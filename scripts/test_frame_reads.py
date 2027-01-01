"""Offline checks for the scratch-frame browser comparison."""

from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_frame_reads as reads


def trials():
    def rows(version, fixed=True):
        checks = {}
        for name in ("parser", "write", "copy", "preview", "reinsert"):
            passed = fixed or name == "parser"
            row = checks[name] = dict(version=version, passed=passed, phase="complete", requests=2,
                                      observations=3 if name == "preview" else 2)
            if not passed:
                row.update(phase="click" if name == "preview" else "scripted", error="unavailable")
        return checks

    controls = dict(chrome=rows("159.0.0.0"), edge=rows("159.0.0.1"), firefox=rows("162.0.1"), webkit=rows("27.2"))
    before = reads.report(dict(dashdom="a"*64, chrome="b"*64), dict(dashdom=rows("2.1.1", False), **controls))
    after = reads.report(dict(dashdom="c"*64, chrome="b"*64), dict(dashdom=rows("2.1.1"), **deepcopy(controls)))
    return before, after


class FrameReads(unittest.TestCase):
    def test_same_markup_in_parser_and_written_board(self):
        control, written = reads.PAGES["parser"], reads.PAGES["write"]
        for page in (control, written):
            self.assertIn(reads.BOARD.encode(), page)
            self.assertIn(reads.READ_BOARD.encode(), page)
        self.assertNotIn(b"iframe", control)
        self.assertIn(b"new DOMParser()", control)
        self.assertNotIn(b"DOMParser", written)
        self.assertIn(b"frame.contentWindow.document", written)
        self.assertEqual(written.count(b"board.write("), 2)
        self.assertEqual(reads.EXPECTED["parser"], reads.EXPECTED["write"])

    def test_frames_are_local_and_require_a_real_click_and_fresh_document(self):
        button = "Show London time"
        self.assertEqual(reads.EXPECTED["preview"], {
            "static": [button, "Wait"], "scripted": [button, "UTC 07:25"], "click": [button, "London 08:25"]})
        answers = {name: list(steps.values())[-1][-1] for name, steps in reads.EXPECTED.items()}
        self.assertEqual(answers, dict(parser="North · G24 · /boards/express", write="North · G24 · /boards/express",
                                       copy="E12 Platform 7", preview="London 08:25", reinsert="Inbound → Outbound"))
        for name, page in reads.PAGES.items():
            self.assertNotIn(answers[name].encode(), page)
            self.assertEqual(page.count(b"<script>"), 1)
            self.assertEqual(page.count(b"</script>"), 1)
            if name != "parser":
                self.assertIn(b'document.createElement("iframe")', page)
                self.assertIn(b"document.body.appendChild(frame)", page)
            for needle in (b".click()", b"srcdoc", b"frame.src", b"fetch(", b"http:"):
                self.assertNotIn(needle, page)
        self.assertIn(b"document.importNode", reads.PAGES["copy"])
        self.assertIn(b"frame.remove()", reads.PAGES["reinsert"])
        self.assertIn(b"outbound === inbound", reads.PAGES["reinsert"])
        self.assertEqual(reads.PAGES["reinsert"].count(b"appendChild(frame)"), 2)

    def test_offline_verify_reads_only_the_supplied_reports(self):
        before, after = trials()
        self.assertEqual(before["passed_tasks"], dict(dashdom=1, chrome=5, edge=5, firefox=5, webkit=5))
        self.assertEqual(after["passed_tasks"]["dashdom"], 5)
        args = ["check_frame_reads.py", "--all-browsers", "--verify", "before.json", "after.json"]
        with (patch.object(sys, "argv", args),
              patch.object(Path, "read_bytes", side_effect=[json.dumps(v).encode() for v in (before, after)]),
              patch.object(reads, "evaluate") as run, redirect_stdout(StringIO())):
            self.assertEqual(reads.main(), 0)
            run.assert_not_called()
        dashdom = reads.report({"dashdom": "c"*64}, {"dashdom": after["checks"]["dashdom"]})
        reads.verify(before, dashdom)
        with self.assertRaises(ValueError):
            reads.verify(before, dashdom, all_browsers=True)

    def test_baseline_failure_must_be_observed_and_controls_must_be_stable(self):
        for index, field, value in (
            (0, "checks.dashdom.parser.passed", False), (0, "checks.dashdom.write.error", "adapter"),
            (0, "checks.dashdom.preview.phase", "scripted"), (1, "checks.dashdom.copy.passed", 1),
            (1, "checks.dashdom.preview.observations", 2), (1, "checks.dashdom.reinsert.requests", 3),
            (1, "page_sha256.write", "d"*64), (0, "expected_sha256", "d"*64),
            (1, "binary_sha256.chrome", "e"*64), (0, "binary_sha256.dashdom", "invalid"),
            (1, "binary_sha256.dashdom", "a"*64), (1, "checks.edge.write.version", "159.1"),
            (0, "passed_tasks.dashdom", 5), (1, "public_corpus_credit", False), (1, "raw", "private"),
        ):
            pair = trials()
            parent = pair[index]
            *fields, key = field.split(".")
            for step in fields:
                parent = parent[step]
            parent[key] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                reads.verify(*pair, all_browsers=True)
        before, after = trials()
        for row in after["checks"]["webkit"].values():
            row["version"] = "27.3"
        with self.assertRaises(ValueError):
            reads.verify(before, after)
        del after["checks"]["webkit"], after["passed_tasks"]["webkit"]
        with self.assertRaises(ValueError):
            reads.verify(before, after)

    def test_missing_or_extra_gets_adapter_failure_and_skipped_reads_fail(self):
        def complete(origin, steps, row):
            row["observations"] = len(steps)
            return True

        for trace in (["index.html"], ["index.html", None], ["index.html"]*3):
            with patch.object(reads, "fixture", return_value=nullcontext(("loopback", trace))):
                row = reads.evaluate(complete)["copy"]
            self.assertEqual(row, dict(phase="requests", passed=False, requests=len(trace), observations=2))
        with patch.object(reads, "fixture", return_value=nullcontext(("loopback", ["index.html"]*2))):
            self.assertFalse(reads.evaluate(lambda *_: True)["preview"]["passed"])
            row = reads.evaluate(MagicMock(side_effect=RuntimeError("private")))["write"]
        self.assertEqual(row, dict(phase="startup", passed=False, error="adapter", requests=2, observations=0))


if __name__ == "__main__":
    unittest.main()
