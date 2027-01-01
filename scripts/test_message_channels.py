"""Offline tests for the document-local MessageChannel comparison."""

from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_message_channels as channels
import check_react_channels as react


def reports():
    def trial(fixed, sha):
        rows = {}
        for engine in channels.ENGINES:
            version = "2.1.1" if engine == "dashdom" else "159.0.0.0"
            rows[engine] = {}
            for name in channels.EXPECTED:
                passed = engine != "dashdom" or fixed or name == "control"
                rows[engine][name] = dict(phase="complete" if passed else "scripted",
                                          passed=passed, requests=2, version=version)
        return channels.report(dict(dashdom=sha * 64, chrome="c" * 64), rows)

    return trial(False, "a"), trial(True, "b")


class MessageChannels(unittest.TestCase):
    def test_published_react_trials_match_the_same_binaries_and_application(self):
        directory = Path(__file__).resolve().parents[1] / "docs/results/message-channels"
        def read(name):
            return json.loads((directory / (name + ".json")).read_bytes())

        channels.verify(read("before"), read("after"))
        pages = read("react-before")["page_sha256"]
        self.assertEqual(set(pages), {"mounted", "hydrated"})
        self.assertNotEqual(pages["mounted"], pages["hydrated"])
        for digest in pages.values():
            self.assertRegex(digest, r"^[a-f0-9]{64}$")
        for stage, fixed in (("before", False), ("after", True)):
            cases = read(stage)
            expected = dict(
                mode="react_channel_loopback", public_corpus_credit=0, passed=fixed,
                binary_sha256=cases["binary_sha256"]["dashdom"], page_sha256=pages,
                packages={name: pin for name, _, pin in react.app.RUNTIMES["react"]},
                checks={mode: dict(app_passed=True, passed=fixed, clean_exit=True, requests=5,
                                   version=cases["checks"]["dashdom"]["control"]["version"],
                                   phase="complete" if fixed else "scheduler",
                                   scheduler="delivered" if fixed else "unsupported")
                        for mode in pages})
            self.assertEqual(json.dumps(read("react-" + stage), sort_keys=True),
                             json.dumps(expected, sort_keys=True))

    def test_pages_require_execution_and_have_no_ready_made_answer(self):
        self.assertEqual(set(channels.PAGES), {"control", "reply", "start", "close", "yield"})
        for name, body in channels.PAGES.items():
            with self.subTest(name=name):
                self.assertEqual(channels.EXPECTED[name]["static"], ["Wait"])
                self.assertIn(b"<output>Wait</output>", body)
                self.assertNotIn(channels.EXPECTED[name]["scripted"][0].encode(), body)
                self.assertEqual(b"new MessageChannel()" in body, name != "control")
                self.assertNotIn(b"setTimeout", body)

    def test_recording_requires_exact_two_document_requests(self):
        for trace in (["/"], ["/", "/script"], ["/", "/", None]):
            with patch.object(channels, "fixture", return_value=nullcontext(("local", trace))):
                row = channels.measure(lambda *_: True)["reply"]
            self.assertEqual(row, dict(phase="requests", passed=False, requests=len(trace)))

    def test_adapter_exceptions_are_preserved_and_redacted(self):
        reader = Mock(side_effect=RuntimeError("private error details"))
        with patch.object(channels, "fixture", return_value=nullcontext(("local", ["/", "/"]))):
            checks = channels.measure(reader)
        self.assertEqual(reader.call_count, 5)
        for row in checks.values():
            self.assertEqual(row, dict(phase="startup", passed=False, requests=2, error="adapter"))

    def test_both_implementations_and_all_reference_results_are_required(self):
        before, after = reports()
        channels.verify(before, after)
        self.assertEqual(before["passed"]["dashdom"], 1)
        self.assertEqual(after["passed"], dict.fromkeys(channels.ENGINES, 5))
        for trial, path, replacement in (
            (0, "binary_sha256.chrome", "d" * 64),
            (1, "binary_sha256.dashdom", "a" * 64),
            (1, "checks.firefox.close.passed", 1),
            (0, "checks.webkit.start.passed", False),
            (1, "checks.dashdom.reply.requests", 3),
            (0, "checks.dashdom.control.phase", "requests"),
            (0, "checks.dashdom.start.phase", "static"),
            (1, "checks.dashdom.yield.error", "adapter"),
            (1, "checks.chrome.reply.version", "160.1.2.3"),
            (1, "checks.edge", {}),
            (1, "passed.dashdom", 4),
            (1, "page_sha256.start", "d" * 64),
            (0, "expected_sha256", "d" * 64),
            (1, "public_corpus_credit", False),
            (1, "private_data", "must be absent"),
        ):
            pair = reports()
            parent = pair[trial]
            *fields, key = path.split(".")
            for field in fields:
                parent = parent[field]
            parent[key] = replacement
            with self.subTest(path=path), self.assertRaises((ValueError, KeyError)):
                channels.verify(*pair)

    def test_offline_command_does_not_launch_any_process(self):
        with (patch.object(sys, "argv", ["check_message_channels.py", "--verify", "a", "b"]),
              patch.object(Path, "read_bytes", side_effect=[json.dumps(v).encode() for v in reports()]),
              patch.object(channels, "measure") as measure, redirect_stdout(StringIO())):
            self.assertEqual(channels.main(), 0)
            measure.assert_not_called()

    def test_native_command_rejects_failed_cases_and_accepts_all_passes(self):
        for status, trial in zip((1, 0), reports(), strict=True):
            with (patch.object(sys, "argv", ["check_message_channels.py", "--dashdom", __file__]),
                  patch.object(channels, "measure", return_value=trial["checks"]["dashdom"]),
                  redirect_stdout(StringIO())):
                self.assertEqual(channels.main(), status)


if __name__ == "__main__":
    unittest.main()
