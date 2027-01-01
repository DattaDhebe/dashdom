"""Check active API planning, MCP scheduling and optional local session isolation."""

import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scale


FLAGS = ["--javascript", "--active-apis"]


class PlanTests(unittest.TestCase):
    def test_opt_in_and_limits(self):
        for flags in (["--active-apis"], [*FLAGS, "--sessions", "501"],
                      [*FLAGS, "--max-rss-mib", "1025"], [*FLAGS, "--timeout-seconds", "31"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                scale.options(["--dashdom", __file__, *flags])
        args = scale.options(["--dashdom", __file__, *FLAGS, "--sessions", "500", "--max-rss-mib", "1024"])
        plan = scale.main(args)
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["schema"], "dashdom-active-apis-scale-v1")
        self.assertEqual(plan["sessions_per_worker"], [25] * 20)
        self.assertEqual((plan["expected_gets"], plan["expected_tool_calls"]), (1500, 4500))
        self.assertEqual((plan["ready_selector"], plan["ready_timeout_ms"]), ("output#ready", 5000))
        self.assertEqual((plan["rss_limit_mib"], plan["timeout_seconds"]), (1024, 30))

    def test_original_active_fixture_and_plain_script_are_distinct(self):
        # Pin the original probe's three generated scripts for each of four tabs.
        self.assertEqual(scale.fixture_digest(4), "ed427c68afa1e8c53a6e4d246209c97bbd0fbc294168f9fdd115e2e567a1b192")
        self.assertNotIn("indexedDB", scale.soak.page("open", "r1-s0"))
        self.assertNotIn("ready_selector", scale.plan(scale.options(["--dashdom", __file__, "--javascript"])))


class BatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.site = Mock(origin="http://loopback")
        self.worker = Mock(slots=range(2))
        self.worker.proc.stdin.drain = AsyncMock()
        self.worker.send.side_effect = range(1, 5)
        self.checks = dict(revisit=0)
        self.active = dict(tool_calls=0, ready_waits=dict(revisit=0))

    def reply(self, key, slot, ready=False):
        who = f"r1-s{slot}"
        text = f"owner={who}|{who}|{who}" if ready else ""
        value = dict(status=200, url=f"{self.site.origin}/revisit/{who}", text=text)
        return dict(id=key, result=dict(structuredContent=value))

    async def test_waits_for_both_tabs_before_validating_state(self):
        # Reversed completion order within each batch must preserve ownership.
        self.worker.receive = AsyncMock(side_effect=[
            self.reply(2, 1), self.reply(1, 0), self.reply(4, 1, True), self.reply(3, 0, True)])
        await scale.batch(self.worker, self.site, "revisit", self.checks, True, self.active)
        calls = [call.args[1] for call in self.worker.send.call_args_list]
        self.assertEqual([call["name"] for call in calls], ["dashdom_navigate"] * 2 + ["dashdom_wait"] * 2)
        for slot in range(2):
            self.assertIs(calls[slot]["arguments"]["javascript"], True)
            self.assertEqual(calls[slot + 2]["arguments"],
                             dict(session_id=f"tab-{slot}", selector="output#ready", timeout_ms=5000))
        self.assertEqual(self.active, dict(tool_calls=4, ready_waits=dict(revisit=2)))
        self.assertEqual(self.checks["revisit"], 2)

    async def test_wait_failure_cannot_pass_on_synchronous_state(self):
        bad = dict(isError=True, structuredContent=dict(error="private text", diagnostic=dict(code="timeout", stage="wait")))
        self.worker.receive = AsyncMock(side_effect=[
            self.reply(1, 0, True), self.reply(2, 1, True), dict(id=3, result=bad)])
        with self.assertRaises(scale.ActiveAPIError) as caught:
            await scale.batch(self.worker, self.site, "revisit", self.checks, True, self.active)
        self.assertEqual(caught.exception.failure,
                         dict(operation="dashdom_wait", reason="tool", code="timeout", stage="wait"))
        self.assertEqual(self.active["ready_waits"]["revisit"], 0)
        self.assertEqual(self.checks["revisit"], 0)


class TinyTests(unittest.IsolatedAsyncioTestCase):
    binary = None

    async def test_two_workers_and_offline_verification(self):
        if not self.binary:
            self.skipTest("supply --dashdom for loopback tests")
        common = ["--sessions", "4", "--tabs-per-worker", "2"]
        args = scale.options(["--dashdom", str(self.binary), *common, *FLAGS, "--run"])
        plan = scale.plan(args)
        report = await scale.run(args, plan)
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(report["ready_waits"], dict(open=4, revisit=4, reopen=4))
        self.assertEqual(report["checks"], dict.fromkeys(scale.soak.PHASES, 4))
        self.assertEqual((report["tool_calls"], report["verified_requests"]), (36, 12))
        self.assertEqual((report["peak_pending_initial_requests"], report["verified_live_sessions"]), (4, 4))
        self.assertNotRegex(json.dumps(report), r"127\.0\.0\.1|owner=|tab-0|r1-s|http:")
        check = scale.options(["--sha256", plan["executable_sha256"], *common, *FLAGS, "--check", "data.json"])
        check.check = Mock()
        check.check.open.return_value = io.BytesIO(json.dumps(report).encode())
        self.assertEqual(scale.main(check)["status"], "verified")
        for changes in (dict(fixture_sha256="c" * 64), dict(ready_timeout_ms=4500), dict(ready_selector="output"),
                        dict(ready_waits=dict(open=4, revisit=4)), dict(ready_waits=dict(report["ready_waits"], open=3)),
                        dict(tool_calls=35), dict(tool_calls=36.0), dict(failure={})):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                scale.verify(dict(report, **changes), plan)
        scripted = scale.plan(scale.options(["--dashdom", str(self.binary), *common, "--javascript"]))
        with self.assertRaises(ValueError):
            scale.verify(dict(report, **scripted), scripted)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    args, rest = parser.parse_known_args()
    TinyTests.binary = args.dashdom
    unittest.main(argv=[sys.argv[0], *rest])
