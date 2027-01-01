"""Offline tests for the no-playback browser comparison."""

from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_media_fallback as media


def trials():
    def rows(version, fixed=True):
        checks = {}
        for name in ("text", "format", "play"):
            passed = fixed or name == "text"
            row = checks[name] = dict(version=version, passed=passed, phase="complete", requests=2, observations=2)
            if not passed:
                row.update(phase="scripted", error="unavailable")
        return checks

    controls = dict(chrome=rows("159.0.0.0"), edge=rows("159.0.0.1"), firefox=rows("162.0.1"), webkit=rows("27.2"))
    before = media.report(dict(dashdom="a"*64, chrome="b"*64), dict(dashdom=rows("2.1.1", False), **controls))
    after = media.report(dict(dashdom="c"*64, chrome="b"*64), dict(dashdom=rows("2.1.1"), **deepcopy(controls)))
    return before, after


class MediaFallback(unittest.TestCase):
    def test_announcement_is_only_produced_by_script(self):
        answer = "G24 now leaves from platform 7"
        self.assertEqual(set(media.PAGES), {"text", "format", "play"})
        for name, page in media.PAGES.items():
            self.assertEqual(media.EXPECTED[name], {"static": ["Wait"], "scripted": [answer]})
            self.assertIn(b"<output>Wait</output>", page)
            self.assertNotIn(answer.encode(), page)
            self.assertEqual(page.count(b"<script>"), 1)
            for needle in (b"http:", b"https:", b"fetch(", b"autoplay", b"<source", b"<video", b"<audio"):
                self.assertNotIn(needle, page)
        self.assertNotIn(b"canPlayType", media.PAGES["text"])
        self.assertNotIn(b".play()", media.PAGES["text"])
        self.assertIn(b'audio.canPlayType("audio/x-dashdom-unsupported") === ""', media.PAGES["format"])

    def test_only_an_expected_promise_rejection_can_trigger_the_video_alternative(self):
        page = media.PAGES["play"]
        self.assertIn(b'document.createElement("video")', page)
        self.assertIn(b'video.src = "data:video/x-dashdom-unsupported,unavailable"', page)
        self.assertIn(b"const pending = video.play()", page)
        self.assertIn(b"pending instanceof Promise", page)
        self.assertIn(b"error instanceof DOMException", page)
        self.assertIn(b'error.name === "NotAllowedError" || error.name === "NotSupportedError"', page)
        self.assertIn(b'catch { finish("Unavailable"); }', page)
        for text in ("Wait", "Playing", "Unavailable", "Unexpected rejection"):
            row = {"observations": 1}
            self.assertFalse(media.observe(row, [text], media.EXPECTED["play"]["scripted"]))
            self.assertEqual(row["observations"], 2)
            self.assertEqual(row.get("error"), "unavailable" if text == "Unavailable" else None)

    def test_replay_requires_both_trials_and_checks_all_supplied_browser_rows(self):
        before, after = trials()
        self.assertEqual(before["passed_tasks"], dict(dashdom=1, chrome=3, edge=3, firefox=3, webkit=3))
        self.assertEqual(after["passed_tasks"]["dashdom"], 3)
        args = ["check_media_fallback.py", "--all-browsers", "--verify", "before.json", "after.json"]
        with (patch.object(sys, "argv", args),
              patch.object(Path, "read_bytes", side_effect=[json.dumps(v).encode() for v in (before, after)]),
              patch.object(media, "evaluate") as run, redirect_stdout(StringIO())):
            self.assertEqual(media.main(), 0)
            run.assert_not_called()
        candidate = media.report({"dashdom": "c"*64}, {"dashdom": after["checks"]["dashdom"]})
        media.verify(before, candidate)
        with self.assertRaises(ValueError):
            media.verify(before, candidate, all_browsers=True)
        for report in (before, after):
            for engine in media.EXTRA:
                del report["checks"][engine], report["passed_tasks"][engine]
        media.verify(before, after)
        with self.assertRaises(ValueError):
            media.verify(before, after, all_browsers=True)

    def test_replay_rejects_changed_inputs_controls_or_outcomes(self):
        for index, field, value in (
            (0, "checks.dashdom.text.passed", False), (0, "checks.dashdom.play.error", "adapter"),
            (0, "checks.dashdom.format.phase", "static"), (1, "checks.dashdom.play.passed", 1),
            (1, "checks.dashdom.play.observations", 1), (1, "checks.dashdom.play.requests", 3),
            (1, "page_sha256.play", "d"*64), (0, "expected_sha256", "d"*64),
            (1, "binary_sha256.chrome", "e"*64), (1, "binary_sha256.dashdom", "a"*64),
            (0, "binary_sha256.dashdom", "invalid"), (1, "checks.edge.format.version", "159.1"),
            (0, "passed_tasks.dashdom", 3), (1, "public_corpus_credit", False), (1, "raw", "private"),
        ):
            pair = trials()
            parent = pair[index]
            *fields, key = field.split(".")
            for step in fields:
                parent = parent[step]
            parent[key] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                media.verify(*pair, all_browsers=True)
        before, after = trials()
        for row in after["checks"]["webkit"].values():
            row["version"] = "27.3"
        with self.assertRaises(ValueError):
            media.verify(before, after)

    def test_incomplete_or_extra_requests_and_adapter_errors_cannot_pass(self):
        def complete(origin, steps, row):
            row["observations"] = len(steps)
            return True

        for trace in (["index.html"], ["index.html", None], ["index.html"]*2 + ["media"]):
            with patch.object(media, "fixture", return_value=nullcontext(("loopback", trace))):
                row = media.evaluate(complete)["play"]
            self.assertEqual(row, dict(phase="requests", passed=False, requests=len(trace), observations=2))
        with patch.object(media, "fixture", return_value=nullcontext(("loopback", ["index.html"]*2))):
            self.assertFalse(media.evaluate(lambda *_: True)["play"]["passed"])
            row = media.evaluate(MagicMock(side_effect=RuntimeError("private")))["format"]
        self.assertEqual(row, dict(phase="startup", passed=False, error="adapter", requests=2, observations=0))


if __name__ == "__main__":
    unittest.main()
