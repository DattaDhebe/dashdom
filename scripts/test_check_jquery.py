"""Offline checks for the jQuery workflow, its controls and published reports."""

from contextlib import nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_jquery as jq


RESULTS = Path(__file__).resolve().parents[1] / "docs/results/jquery"
ORIGIN = "http://127.0.0.1:12345"
REQUESTS = [jq.INDEX, jq.INDEX, jq.SCRIPT]


class JQueryTests(unittest.TestCase):
    def test_published_trials_use_the_same_inputs_and_paired_executables(self):
        builds = json.loads((RESULTS / "paired.json").read_bytes())["run"]["builds"]
        self.assertNotEqual(builds["baseline"]["sha256"], builds["candidate"]["sha256"])
        self.assertEqual(set(jq.ARCHIVES), {"3.7.1", "4.0.0"})
        self.assertEqual(sha256(jq.PAGE).hexdigest(), "b3c3ae4c47ac7942f1942ecb44ad72e50253c05748dc649ef0445391a33e1c37")
        chrome = "4b1329067f1aff5e187ddee67383f26281951f6435569cd5129659b7b429d521"
        for side, passed in (("baseline", False), ("candidate", True)):
            with self.subTest(side=side):
                report = json.loads((RESULTS / f"{side}.json").read_bytes())
                self.assertEqual(report["mode"], "jquery_loopback")
                self.assertEqual(report["public_corpus_credit"], 0)
                self.assertEqual(report["archives_sha256"], jq.ARCHIVES)
                self.assertEqual(report["page_sha256"], sha256(jq.PAGE).hexdigest())
                self.assertEqual(report["binary_sha256"], dict(dashdom=builds[side]["sha256"], chrome=chrome))
                self.assertIs(report["passed"], passed)
                self.assertEqual(set(report["checks"]), set(jq.ARCHIVES))
                for row in report["checks"].values():
                    self.assertEqual(row, dict(
                        chrome=dict(phase="complete", passed=True, version="159.0.8154.112", requests=3),
                        dashdom=dict(phase="complete" if passed else "scripted", passed=passed,
                                     version=builds[side]["server"]["version"], requests=3)))

    def test_other_results_identify_the_same_candidate(self):
        def report(name):
            return json.loads((RESULTS / f"{name}.json").read_bytes())

        digest = report("candidate")["binary_sha256"]["dashdom"]
        self.assertEqual(report("mcp")["sha256"], digest)
        self.assertEqual(report("script-500")["executable_sha256"], digest)
        clients = report("playwright")
        self.assertEqual(clients["binary_sha256"], digest)
        self.assertEqual(set(clients["results"]), {"node", "python"})
        for results in clients["results"].values():
            self.assertEqual([key for key, value in results.items() if value != "pass"], ["read.all"])
        legacy = report("legacy")
        self.assertEqual(legacy["executable_sha256"], digest)
        self.assertEqual((legacy["baseline"], legacy["phase"], legacy["status"]),
                         ("1.0.0", "complete", "passed"))
        self.assertEqual((legacy["tool_schemas"], legacy["client_loopback_requests"]), (22, 11))

    def test_corrupt_archive_rejected_before_extraction_or_launch(self):
        with TemporaryDirectory() as directory, patch.object(jq.tarfile, "open") as unpack:
            for version in jq.ARCHIVES:
                (Path(directory) / f"jquery-{version}.tgz").write_bytes(b"damaged")
                with self.assertRaisesRegex(ValueError, "Unexpected jQuery"):
                    jq.resources(Path(directory), version)
            unpack.assert_not_called()

    def test_request_order_and_count_required_even_with_matching_output(self):
        for paths in (REQUESTS[:-1], REQUESTS[::-1], REQUESTS + [None], REQUESTS + [jq.SCRIPT]):
            with self.subTest(paths=paths), patch.object(jq, "fixture", return_value=nullcontext((ORIGIN, paths))):
                self.assertEqual(jq.check({}, lambda *_: True), dict(phase="requests", passed=False, requests=len(paths)))

    def test_cli_requires_static_control_scripted_state_and_successful_click(self):
        page = dict(url=ORIGIN + "/" + jq.INDEX)
        waiting, ready, answer = (dict(texts=row) for row in jq.EXPECTED)
        for phase, replies in (
            ("static", [page, answer]),
            ("scripted", [page, waiting, page, waiting]),
            ("click", [page, waiting, page, ready, None]),
            ("click", [page, waiting, page, ready, page, ready]),
            ("complete", [page, waiting, page, ready, page, answer]),
        ):
            output = StringIO()
            with (self.subTest(phase=phase), redirect_stdout(output),
                  patch.object(sys, "argv", ["check_jquery.py", __file__, "."]),
                  patch.object(jq, "resources"), patch.object(jq, "fixture", return_value=nullcontext((ORIGIN, REQUESTS))),
                  patch.object(jq.asyncio, "create_subprocess_exec", new_callable=AsyncMock),
                  patch.object(jq, "Worker") as start, patch.object(jq, "call", new_callable=AsyncMock) as call):
                worker = start.return_value
                worker.handshake = AsyncMock(return_value="2.1.1")
                worker.close = AsyncMock(return_value=True)
                call.side_effect = replies * len(jq.ARCHIVES)
                passed = phase == "complete"
                self.assertEqual(jq.main(), 0 if passed else 1)
                report = json.loads(output.getvalue())
                self.assertIs(report["passed"], passed)
                for version in jq.ARCHIVES:
                    self.assertEqual(report["checks"][version]["dashdom"]["phase"], phase)
                self.assertEqual(worker.close.await_count, len(jq.ARCHIVES))
                calls = call.await_args_list
                self.assertIs(calls[0].kwargs["javascript"], False)
                if passed:
                    self.assertIs(calls[2].kwargs["javascript"], True)
                    self.assertEqual(calls[4].args[1], "dashdom_click")
                    self.assertEqual(calls[4].kwargs["target"], {"role": "button", "name": "Show route"})


if __name__ == "__main__":
    unittest.main()
