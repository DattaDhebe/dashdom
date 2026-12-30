"""Verify the paired reports and fixture offline, without launching a browser."""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dedicated_worker as worker


ORIGIN = "http://127.0.0.1:41321"
TRACE = [worker.PAGE, worker.SCRIPT]
ANSWER = json.dumps(list(worker.EXPECTED.values()))


class WorkerFixture(unittest.TestCase):
    def test_saved_pair_uses_matching_fixture_and_reference_engines(self):
        directory = Path(__file__).resolve().parents[2] / "docs/results/web-api"
        digest = hashlib.sha256(worker.HTML + b"\0" + worker.WORKER).hexdigest()
        baseline = json.loads((directory / "sse-after.json").read_bytes())["dashdom_sha256"]
        versions = {}
        for phase in ("before", "after"):
            report = json.loads((directory / f"worker-{phase}.json").read_bytes())
            self.assertEqual(report["format"], "dashdom-local-dedicated-worker-v1")
            self.assertEqual(report["fixture_sha256"], digest)
            self.assertEqual(report["public_corpus_credit"], 0)
            self.assertEqual(report["expected"], worker.EXPECTED)
            self.assertRegex(report["dashdom_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(report["dashdom_sha256"] == baseline, phase == "before")
            self.assertIs(report["verified_by_all"], phase == "after")
            self.assertEqual(set(report["engines"]), {"dashdom", "chrome", "edge", "firefox"})
            for name, row in report["engines"].items():
                self.assertTrue(row["version"])
                if name != "dashdom":
                    self.assertEqual(versions.setdefault(name, row["version"]), row["version"])
                passed = name != "dashdom" or phase == "after"
                self.assertIs(row["passed"], passed)
                self.assertEqual(row["control"], dict(requests=TRACE[:1], failed=[]))
                self.assertEqual(row["scripted"], dict(requests=TRACE if passed else TRACE[:1],
                                                       failed=[] if passed else ["requests"]))

    def test_static_control_and_ordered_gets(self):
        self.assertEqual(worker.compare(False, ["pending"], TRACE[:1]), [])
        self.assertEqual(worker.compare(False, [ANSWER], TRACE[:1]), ["control"])
        self.assertEqual(worker.compare(False, ["pending"], TRACE), ["requests"])
        self.assertEqual(worker.compare(True, [ANSWER], TRACE), [])
        for paths in ([], TRACE[:1], TRACE[::-1], TRACE * 2, TRACE + ["unexpected"]):
            self.assertEqual(worker.compare(True, [ANSWER], paths), ["requests"])
        for texts in ([], [ANSWER] * 2, ["pending"], ["[]"], ["{}"], ["null"], ["x" * 1025]):
            self.assertEqual(worker.compare(True, texts, TRACE), ["output"])

    def test_all_named_observations_and_json_types(self):
        for index, key in enumerate(worker.EXPECTED):
            values = json.loads(ANSWER)
            values[index] = None
            self.assertEqual(worker.compare(True, [json.dumps(values)], TRACE), [key])
        values = json.loads(ANSWER)
        values[4] = 1
        values[5][1]["route"]["stops"][0] = "changed on page"
        values[6][1]["route"]["stops"][1] = "changed in worker"
        self.assertEqual(worker.compare(True, [json.dumps(values)], TRACE),
                         ["worker_global", "queued_reply", "followup_reply"])
        reordered = json.dumps(json.loads(ANSWER), sort_keys=True)
        self.assertEqual(worker.compare(True, [reordered], TRACE), [])

    @patch.object(worker.subprocess, "check_output")
    def test_native_is_origin_pinned_and_waits_only_with_scripts(self, run):
        run.return_value = json.dumps(dict(url=ORIGIN + worker.PAGE, elements=[dict(text="pending")]))
        for enabled in (False, True):
            self.assertEqual(worker.native("fixture", ORIGIN, enabled), ["pending"])
            command = run.call_args.args[0]
            self.assertEqual(command[1:4], ["--allow-private-network", "--allow-origin", ORIGIN])
            self.assertEqual("--no-js" in command, not enabled)
            self.assertEqual("output#done" in command, enabled)
        run.return_value = json.dumps(dict(url=ORIGIN + "/other", elements=[]))
        with self.assertRaises(ValueError):
            worker.native("fixture", ORIGIN, True)

    def test_reference_routes_only_the_expected_gets(self):
        for enabled, extra in [(True, None), (False, None), (False, worker.SCRIPT),
                               (True, worker.SCRIPT), (True, "/other")]:
            browser = MagicMock()
            context = browser.new_context.return_value.__enter__.return_value
            page = context.new_page.return_value
            page.url = ORIGIN + worker.PAGE
            page.goto.return_value.status = 200
            page.locator.return_value.all_text_contents.return_value = ["pending"]

            def intercept(_, handler):
                for path in worker.paths(enabled):
                    route = MagicMock()
                    route.request = SimpleNamespace(method="GET", url=ORIGIN + path)
                    handler(route)
                    route.continue_.assert_called_once()
                if extra:
                    route = MagicMock()
                    route.request = SimpleNamespace(method="GET", url=ORIGIN + extra)
                    handler(route)
                    route.abort.assert_called_once()
                    route.continue_.assert_not_called()

            context.route.side_effect = intercept
            with self.assertRaises(ValueError) if extra else nullcontext():
                worker.reference(browser, ORIGIN, enabled)
            self.assertEqual(page.locator.return_value.wait_for.called, enabled)

    def test_launch_timeout_and_scrubbed_errors(self):
        self.assertEqual(worker.attempt(None, "chrome", True), dict(failed=["launch"], requests=[]))
        adapter = SimpleNamespace(executable="fixture")
        for error, status in [(subprocess.TimeoutExpired(ORIGIN, 15), "timeout"), (ValueError(ORIGIN), "adapter")]:
            with patch.object(worker, "fixture", return_value=nullcontext((ORIGIN, TRACE[:1]))), \
                    patch.object(worker, "native", side_effect=error):
                self.assertEqual(worker.attempt(adapter, "dashdom", True),
                                 dict(failed=[status], requests=TRACE[:1]))

    def test_report_schema_and_missing_reference(self):
        binary = Path(__file__)
        adapter = SimpleNamespace(executable=binary, browser=None, version="1.0.0")
        for missing in (False, True):
            engines = dict.fromkeys(("dashdom", "chrome", "edge", "firefox"), adapter)
            if missing:
                engines["edge"] = None

            def fixture(enabled):
                return nullcontext((ORIGIN, worker.paths(enabled)))

            def answer(_, origin, enabled):
                return [ANSWER if enabled else "pending"]

            with patch.object(worker, "engines", return_value=engines), \
                    patch.object(worker, "fixture", side_effect=fixture), \
                    patch.object(worker, "native", side_effect=answer), \
                    patch.object(worker, "reference", side_effect=answer):
                report = worker.run(SimpleNamespace(dashdom=binary))
            self.assertEqual(report["format"], "dashdom-local-dedicated-worker-v1")
            self.assertEqual(report["public_corpus_credit"], 0)
            digest = hashlib.sha256(worker.HTML + b"\0" + worker.WORKER).hexdigest()
            self.assertEqual(report["fixture_sha256"], digest)
            self.assertEqual(report["dashdom_sha256"], hashlib.sha256(binary.read_bytes()).hexdigest())
            self.assertEqual(report["expected"], worker.EXPECTED)
            self.assertIs(report["verified_by_all"], not missing)
            self.assertEqual(set(report["engines"]), set(engines))
            self.assertNotIn(ORIGIN, json.dumps(report))
            for name, row in report["engines"].items():
                launched = engines[name] is not None
                failed = [] if launched else ["launch"]
                self.assertEqual(row, dict(version=adapter.version if launched else None, passed=launched,
                    control=dict(requests=TRACE[:1] if launched else [], failed=failed),
                    scripted=dict(requests=TRACE if launched else [], failed=failed)))


if __name__ == "__main__":
    unittest.main()
