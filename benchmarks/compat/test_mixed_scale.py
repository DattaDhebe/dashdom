"""Replay the mixed tab fixture and optionally run four tabs on loopback."""

import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scale


FLAGS = ["--javascript", "--active-apis", "--mixed-apis"]


class PlanTests(unittest.TestCase):
    def test_requires_both_script_and_active_api_flags(self):
        for flags in ([], ["--javascript"], ["--active-apis"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                scale.options(["--dashdom", __file__, *flags, "--mixed-apis"])

    def test_original_mixed_trial_pages_and_limits(self):
        # These hashes cover the generated open, revisit and reopen scripts
        # from the original four- and 500-tab mixed API experiments.
        self.assertEqual(scale.fixture_digest(4, mixed=True),
                         "0fbc8067f20709f600a787cc54f8a2d7fcce283073a474fab150176972eabbed")
        args = scale.options(["--dashdom", __file__, *FLAGS, "--sessions", "500", "--max-rss-mib", "1024"])
        plan = scale.main(args)
        self.assertEqual(plan["fixture_sha256"], "ebec6022b3c44ea2b0f07fffa1fc6e78cd778625743fde656a7e026294241625")
        self.assertEqual(plan["schema"], "dashdom-mixed-apis-scale-v1")
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["sessions_per_worker"], [25] * 20)
        self.assertEqual((plan["expected_gets"], plan["expected_tool_calls"]), (1500, 4500))
        self.assertEqual((plan["timeout_seconds"], plan["rss_limit_mib"]), (30, 1024))

    def test_mixed_script_runs_before_readiness_and_leaves_other_pages_unchanged(self):
        for phase in scale.NAVIGATIONS:
            original = scale.active_page(phase, "r1-s2")
            mixed = scale.active_page(phase, "r1-s2", mixed=True)
            self.assertEqual(original, scale.active_page(phase, "r1-s2"))
            self.assertNotIn("fetch(", original)
            self.assertNotIn("@owner", mixed)
            self.assertIn("new Blob(['owner=r1-s2']", mixed)
            self.assertLess(mixed.index("tx.oncomplete"), mixed.index("await fetch(key)"))
            self.assertLess(mixed.index("await again.text()"), mixed.index("id='ready'"))


class TinyTests(unittest.IsolatedAsyncioTestCase):
    binary = None

    async def test_mixed_run_and_replay_rejects_incomplete_or_unmixed_results(self):
        if not self.binary:
            self.skipTest("supply --dashdom for loopback tests")
        common = ["--sessions", "4", "--tabs-per-worker", "2", "--javascript", "--active-apis"]
        args = scale.options(["--dashdom", str(self.binary), *common, "--mixed-apis", "--run"])
        plan = scale.plan(args)
        report = await scale.run(args, plan)
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(report["checks"], dict.fromkeys(scale.soak.PHASES, 4))
        self.assertEqual(report["ready_waits"], dict(open=4, revisit=4, reopen=4))
        self.assertEqual((report["tool_calls"], report["verified_requests"]), (36, 12))
        self.assertNotRegex(json.dumps(report), r"127\.0\.0\.1|owner=|tab-0|r1-s|blob:")
        check = scale.options(["--sha256", plan["executable_sha256"], *common, "--mixed-apis",
                               "--check", "mixed.json"])
        check.check = Mock()
        check.check.open.return_value = io.BytesIO(json.dumps(report).encode())
        self.assertEqual(scale.main(check)["status"], "verified")
        active = scale.plan(scale.options(["--dashdom", str(self.binary), *common]))
        with self.assertRaises(ValueError):
            scale.verify(report, active)
        for changes in (dict(schema=active["schema"]), dict(fixture_sha256=active["fixture_sha256"]),
                        dict(ready_waits=dict(open=4, revisit=3, reopen=4)), dict(tool_calls=35),
                        dict(verified_requests=13), dict(phase="revisit", status="failed", reason="MemoryError")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                scale.verify(dict(report, **changes), plan)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    args, rest = parser.parse_known_args()
    TinyTests.binary = args.dashdom
    unittest.main(argv=[sys.argv[0], *rest])
