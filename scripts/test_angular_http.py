"""Offline scoring and provenance checks for the lazy Angular timetable."""
from contextlib import nullcontext
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_angular_http as angular


ORIGIN = "http://127.0.0.1:12345"
FILES = {"/app.js": b"app", "/chunk-ABCDEF12.js": b"shared",
         "/timetable-01234567.js": b"lazy", angular.API: angular.PAYLOAD}
TRACE = angular.trace_plan(FILES)


class AngularHttpTests(unittest.TestCase):
    def test_shared_template_and_pinned_backends(self):
        pages = angular.documents()
        self.assertEqual(set(pages), {"plain", "xhr", "fetch"})
        for backend, markup in pages.items():
            self.assertNotIn(angular.ANSWER.encode(), markup)
            self.assertEqual(markup.replace(f'<body data-backend="{backend}">'.encode(), b"<body>"),
                             angular.source_bytes("angular/index.html"))
        for files in ({**FILES, "/unexpected.js": b""}, {angular.API: b""}):
            with self.assertRaises(ValueError):
                angular.trace_plan(files)

    def native(self, *, early=False, duplicate=False, clean=True, error=None, **final):
        trace = []
        worker = MagicMock()
        worker.close.return_value = clean
        steps = iter(angular.STEPS)

        def call(tool, **args):
            if tool == "dashdom_navigate":
                trace.extend(TRACE if early else TRACE[:3])
            if tool == "dashdom_click" and args["target"]["name"] == "View timetable":
                if not early:
                    trace.extend(TRACE[3:])
                if duplicate:
                    trace.append(angular.API)
            if tool == "dashdom_wait" and args["text"] == "Departures for G24" and error:
                raise error
            if tool == "dashdom_extract":
                stage, _, path, texts = next(steps)
                data = dict(url=ORIGIN + path, texts=texts)
                if stage == "lookup":
                    data.update(final)
                return data

        worker.call.side_effect = call
        with patch.object(angular, "fixture", return_value=nullcontext((ORIGIN, trace))), \
             patch.object(angular, "Worker", return_value=worker):
            row = angular.attempt(angular.native, "binary", FILES, b"")
        worker.close.assert_called_once_with()
        return row

    def test_exact_route_and_response_are_required(self):
        self.assertEqual(self.native(), dict(stage="lookup", result="exact", clean=True, requests=5, passed=True))
        self.assertEqual(self.native(url=ORIGIN + "/")["result"], "navigation")
        self.assertEqual(self.native(texts=["Departures for G24", "Platform 4"])["result"], "output")
        self.assertEqual(self.native(clean=False)["result"], "cleanup")
        self.assertEqual(self.native(early=True)["stage"], "mount")
        self.assertEqual(self.native(early=True)["result"], "requests")
        self.assertEqual(self.native(duplicate=True)["result"], "requests")

    def test_worker_failures_are_redacted_and_close_the_worker(self):
        for error, expected in ((RuntimeError('{"code":"timeout","text":"private"}'), "wait_timeout"),
                                (RuntimeError("private data"), "adapter")):
            row = self.native(error=error)
            self.assertFalse(row["passed"])
            self.assertEqual(row["result"], expected)
            self.assertNotRegex(json.dumps(row), "private|127[.]0[.]0[.]1")

    def test_reference_checks_errors_and_closes_the_context(self):
        for errors in ([], ["private"]):
            trace = []
            browser = MagicMock()
            context = browser.new_context.return_value
            page = context.__enter__.return_value.new_page.return_value
            page.on.side_effect = lambda _, callback: [callback(e) for e in errors]
            page.goto.side_effect = lambda _: trace.extend(TRACE[:3])
            reads = iter(angular.STEPS)

            def mounted():
                stage, _, path, texts = next(reads)
                page.url = ORIGIN + path
                page.locator.return_value.all_text_contents.return_value = texts
                if stage == "lookup":
                    trace.extend(TRACE[3:])

            page.get_by_role.return_value.wait_for.side_effect = mounted
            with patch.object(angular, "fixture", return_value=nullcontext((ORIGIN, trace))):
                row = angular.attempt(angular.reference, browser, FILES, b"")
            context.__exit__.assert_called_once()
            self.assertEqual(row["result"], "browser_error" if errors else "exact")
            self.assertNotIn("private", json.dumps(row))

    def test_verify_binds_reports_to_fixtures_and_exact_successes(self):
        row = self.native()
        wins = {name: row.copy() for name in angular.BACKENDS}
        before = dict(mode="angular_http_loopback", public_corpus_credit=0, passed=False,
                      binary_sha256={"dashdom": "1" * 64, "chrome": "2" * 64},
                      versions={"dashdom": "dashdom 2.1.1", "chrome": "159.0.1.1"},
                      inputs_sha256=angular.pins(FILES, angular.documents()),
                      checks={"dashdom": {**wins, "xhr": dict(row, result="wait_timeout", passed=False)},
                              "chrome": wins})
        after = dict(before, passed=True, binary_sha256={"dashdom": "3" * 64},
                     versions={"dashdom": "dashdom 2.1.1"}, checks={"dashdom": wins})
        angular.verify(before, after)
        for path, value in [
            (("binary_sha256", "dashdom"), "1" * 64),
            (("inputs_sha256", "assets", "/app.js"), "4" * 64),
            (("checks", "dashdom", "xhr", "requests"), 4),
            (("checks", "dashdom", "fetch", "clean"), False),
            (("checks", "dashdom", "plain", "passed"), 1),
            (("checks", "dashdom", "xhr", "result"), "output"),
            (("checks", "dashdom", "xhr", "detail"), "private"),
            (("passed",), False),
        ]:
            changed = deepcopy(after)
            target = changed
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                angular.verify(before, changed)


if __name__ == "__main__":
    unittest.main()
