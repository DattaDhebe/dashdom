"""Offline assertions for the local startup recovery comparison."""
from contextlib import nullcontext
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recovery as r

ORIGIN = "http://127.0.0.1:5001"
TEST = r.CASES["missing_static_import"]
PAGE = dict(url=ORIGIN + r.PAGE, status=200, control=dict(texts=["Wait"], initialized=True),
            texts=[TEST["expected"]], script_issues=TEST["issues"])


class Recovery(unittest.TestCase):
    def test_reference_is_limited_to_one_origin_and_declared_gets(self):
        def allowed(path, kind="script", method="GET", script=TEST["script"]):
            req = SimpleNamespace(method=method, resource_type=kind, url=ORIGIN + path)
            return r.permitted(ORIGIN, script, req)

        self.assertTrue(allowed(r.PAGE, "document", script=None))
        self.assertTrue(allowed(TEST["script"]))
        self.assertFalse(allowed(TEST["script"], script=None))
        self.assertFalse(allowed(TEST["script"], method="POST"))
        self.assertFalse(allowed(TEST["script"], "fetch"))
        self.assertFalse(allowed("0" + TEST["script"]))
        self.assertFalse(allowed("/throws.js"))

    @patch.object(r.subprocess, "check_output")
    def test_strict_requires_a_javascript_failure_with_static_control(self, command):
        def strict(**changes):
            page = dict(url=ORIGIN + r.PAGE, status=200, control=dict(texts=["Wait"], initialized=False),
                        error="javascript")
            page.update(changes)
            command.return_value = json.dumps(dict(pages=[page])).encode()
            return r.native("binary", ORIGIN, TEST, False)

        self.assertEqual(strict(), "pass")
        args = command.call_args.args[0]
        self.assertEqual(args[1:6], ["--allow-private-network", "--allow-origin", ORIGIN,
                                    "crawl", ORIGIN + r.PAGE])
        self.assertNotIn("--recover-scripts", args)
        self.assertEqual(strict(error="robots"), "strict")
        self.assertEqual(strict(texts=["Wait"]), "strict")
        self.assertEqual(strict(control=dict(texts=[])), "control")
        self.assertEqual(strict(script_issues=TEST["issues"]), "diagnostics")

    @patch.object(r.subprocess, "check_output")
    def test_recovery_requires_exact_output_and_counters(self, command):
        def recover(**changes):
            command.return_value = json.dumps(dict(pages=[{**PAGE, **changes}])).encode()
            return r.native("binary", ORIGIN, TEST, True)

        self.assertEqual(recover(), "pass")
        self.assertIn("--recover-scripts", command.call_args.args[0])
        self.assertEqual(recover(error="javascript"), "read_failed")
        self.assertEqual(recover(texts=["Wait"]), "output")
        self.assertEqual(recover(script_issues={**TEST["issues"], "failed_sources": 0}), "diagnostics")
        self.assertEqual(recover(detail="private callback detail"), "redaction")

    @patch.object(r, "fixture")
    def test_missing_reordered_or_duplicate_requests_and_adapter_errors_fail_closed(self, fixture):
        trace = [r.PAGE, TEST["script"]]
        for actual in (trace[:-1], trace[::-1], trace * 2, trace + ["unexpected"]):
            fixture.return_value = nullcontext((ORIGIN, actual))
            self.assertEqual(r.attempt(lambda *_: "pass", None, TEST, True), "requests")
        fixture.return_value = nullcontext((ORIGIN, trace))
        with patch.object(r, "reference", side_effect=ValueError("private callback detail")):
            self.assertEqual(r.attempt(r.reference, None, TEST, True), "adapter")


if __name__ == "__main__":
    unittest.main()
