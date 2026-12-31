"""Offline planning checks and optional two- to four-session native trials."""

import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scale
import scale_chart


class PlanTests(unittest.TestCase):
    def test_published_500_tab_trials_and_chart(self):
        # Rendering replays both plans against the digest from the paired test.
        folder = scale_chart.REPORTS
        self.assertEqual((folder / "working-set.svg").read_bytes(), scale_chart.chart().encode())
        binary = json.loads((folder / "scripted-500.json").read_bytes())["executable_sha256"]
        for name in ("scripted-100", "legacy", "playwright"):
            report = json.loads((folder / f"{name}.json").read_bytes())
            self.assertEqual(report.get("executable_sha256", report.get("binary_sha256")), binary)

    def test_large_plan_does_not_launch(self):
        for flags, schema in (([], "dashdom-static-scale-v1"),
                              (["--javascript"], "dashdom-scripted-scale-v1")):
            with self.subTest(schema=schema), patch.object(scale.asyncio, "run", side_effect=AssertionError):
                args = scale.options(["--dashdom", __file__, "--sessions", "500", *flags])
                plan = scale.main(args)
                self.assertEqual(plan["status"], "planned")
                self.assertEqual(plan["schema"], schema)
                self.assertIs(plan["javascript"], bool(flags))
                self.assertEqual(plan["sessions_per_worker"], [25] * 20)
                self.assertEqual((plan["expected_gets"], plan["expected_tool_calls"]), (1500, 3000))
                with self.assertRaises(ValueError):
                    scale.verify(plan, scale.plan(args))

    def test_pinned_digest_can_only_verify(self):
        sha = "c" * 64
        for flags in (["--sha256", sha, "--run"], ["--sha256", sha],
                      ["--sha256", "x", "--check", "data.json"],
                      ["--sha256", sha, "--dashdom", __file__, "--check", "data.json"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                scale.options(flags)
        config = scale.options(["--sha256", sha, "--check", "data.json"])
        with patch.object(scale, "digest", side_effect=AssertionError):
            self.assertEqual(scale.plan(config)["executable_sha256"], sha)

    def test_caps(self):
        for flags in ("--sessions 501", "--sessions 0", "--tabs-per-worker 26",
                      "--sessions 21 --tabs-per-worker 1", "--timeout-seconds 31",
                      "--max-rss-mib 0", "--max-rss-mib 1025", "--run --check trial.json"):
            with self.subTest(flags=flags), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                scale.options(["--dashdom", __file__, *flags.split()])


class TinyTests(unittest.IsolatedAsyncioTestCase):
    binary = None

    def setUp(self):
        if not self.binary:
            self.skipTest("supply --dashdom for loopback tests")

    def args(self, n, *flags):
        return scale.options(["--dashdom", str(self.binary), "--sessions", str(n),
                              "--tabs-per-worker", "2", "--run", *flags])

    async def test_four_sessions_across_two_workers(self):
        await self.check_session_trial("snapshot", "interact")

    async def test_scripted_sessions_across_two_workers(self):
        await self.check_session_trial("interact", "snapshot", "--javascript")

    async def check_session_trial(self, phase, other, *flags):
        args = self.args(4, *flags)
        plan = scale.plan(args)
        report = await scale.run(args, plan)
        self.assertEqual(report["status"], "passed", report)
        phases = ("open", phase, "revisit", "close", "reopen", "release")
        self.assertEqual(report["checks"], dict.fromkeys(phases, 4))
        memory = report["sampled_worker_rss_bytes"]
        self.assertGreater(memory[phase], 0)
        self.assertNotIn(other, memory)
        self.assertEqual(report["sessions_per_worker"], [2, 2])
        self.assertEqual(report["verified_live_sessions"], 4)
        self.assertEqual(report["peak_pending_initial_requests"], 4)
        self.assertEqual(report["verified_requests"], 12)
        self.assertTrue(report["clean_exit"])
        self.assertNotRegex(json.dumps(report), r"127\.0\.0\.1|owner=|tab-0|r1-s|http:")
        check = self.args(4, *flags)
        check.run, check.check = False, Mock()
        check.check.open.return_value = io.BytesIO(json.dumps(report).encode())
        self.assertEqual(scale.main(check)["status"], "verified")
        other_plan = scale.plan(self.args(4) if flags else self.args(4, "--javascript"))
        with self.assertRaises(ValueError):
            scale.verify(report, other_plan)
        with self.assertRaises(ValueError):
            scale.verify(dict(report, **other_plan), other_plan)
        for changes in (dict(clean_exit=False), dict(verified_requests=11), dict(verified_live_sessions=3),
                        dict(peak_pending_initial_requests=3), dict(executable_sha256="x" * 64),
                        dict(checks=dict(report["checks"], release=3)),
                        dict(checks={**report["checks"], other: 4}),
                        dict(sampled_worker_rss_bytes={**memory, other: memory[phase]}),
                        dict(sampled_worker_rss_bytes=dict(memory, unavailable=1))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                scale.verify(dict(report, **changes), plan)

    async def test_wrong_snapshot_stops_and_reaps_the_worker(self):
        await self.check_corrupt_reply("snapshot", "url")

    async def test_wrong_scripted_state_stops_and_reaps_the_worker(self):
        await self.check_corrupt_reply("interact", "text", "--javascript")

    async def check_corrupt_reply(self, phase, field, *flags):
        args = self.args(2, *flags)
        receive = scale.soak.Worker.receive

        async def corrupt(worker):
            reply = await receive(worker)
            if reply["id"] == 5:  # Two startup replies and two opens precede the live check.
                reply["result"]["structuredContent"][field] = "wrong-document"
            return reply

        with patch.object(scale.soak.Worker, "receive", corrupt):
            report = await scale.run(args, scale.plan(args))
        self.assertEqual((report["status"], report["phase"]), ("failed", phase))
        self.assertEqual(report["verified_live_sessions"], 0)
        self.assertEqual(report["requests"], 2)
        self.assertNotRegex(json.dumps(report), r"wrong-document|127\.0\.0\.1|owner=|tab-0|r1-s|http:")
        # An unread reply can make the protocol exit unclean even when the
        # process exits normally. Every started process must still be reaped.
        self.assertEqual((report["workers_started"], report["workers_reaped"]), (1, 1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    args, rest = parser.parse_known_args()
    TinyTests.binary = args.dashdom
    unittest.main(argv=[sys.argv[0], *rest])
