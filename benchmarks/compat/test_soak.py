"""Offline checks, plus tiny loopback tests when --dashdom is supplied."""

import argparse
import asyncio
from collections import Counter
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import soak
from check_endurance import verify


class EnduranceChecks(unittest.TestCase):
    """Synthetic totals exercise the checker only. No measured duration credit."""

    def report(self):
        rounds = 1441
        n = 100 * rounds
        return dict(schema="dashdom-soak-v1", status="passed", phase="complete", clean_exit=True,
                    executable_sha256="a" * 64, origin="loopback", requested_seconds=86400,
                    requested_rounds=None, sessions=100, sessions_per_worker=[25] * 4,
                    peak_open_sessions=100, peak_pending_initial_requests=100,
                    interval_ms=60000, round_timeout_seconds=30, elapsed_seconds=86402,
                    active_ms=1441000,
                    rounds_passed=rounds, rounds_started=rounds, max_start_gap_ms=60100,
                    samples_started=n, samples_passed=n, samples_failed=0, samples_incomplete=0,
                    requests=3 * n, checks=dict.fromkeys(soak.PHASES, n),
                    last_samples=[dict(slot=i, status="passed", phase="release", elapsed_ms=1000)
                                  for i in range(100)],
                    session_completion_ms=dict(count=n, p50=1000, p95=1100, p99=1200),
                    rss_limit_mib=512, sampled_worker_rss_bytes=dict(
                        samples=1 + 2 * rounds, unavailable=0, initial=100, peak=400,
                        last_open=300, last_release=200))

    def test_full_duration_checked_against_independent_limits(self):
        report = self.report()
        self.assertEqual(verify(report, "a" * 64, 512)["samples"], 144100)
        for digest, limit in [("b" * 64, 512), ("a" * 64, 256)]:
            with self.assertRaises(ValueError):
                verify(report, digest, limit)

    def test_rejects_partial_trials_and_wrong_counts(self):
        for key, value in [("status", "running"), ("phase", "completed_round"),
                           ("clean_exit", False), ("elapsed_seconds", 86399.999),
                           ("elapsed_seconds", 86500), ("active_ms", 86402000),
                           ("active_ms", 1), ("active_ms", 1441), ("reason", "unclean"),
                           ("failed_phase_ms", 125), ("fixture_errors", {"cookie": 1}),
                           ("elapsed_seconds", float("nan")), ("requested_rounds", 1000),
                           ("max_start_gap_ms", 90001), ("max_start_gap_ms", 1),
                           ("rounds_started", 1442), ("peak_pending_initial_requests", 99),
                           ("sessions_per_worker", [25.0] * 4), ("sessions", 100.0),
                           ("samples_failed", False), ("samples_incomplete", 0.0),
                           ("samples_failed", 1), ("requests", 1)]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                verify(dict(self.report(), **{key: value}), "a" * 64, 512)

    def test_checks_samples_memory_and_all_release_phases(self):
        for field, key, value in [("last_samples", "slot", 99), ("last_samples", "status", "failed"),
                                  ("last_samples", "worker", 0), ("last_samples", "batch_elapsed_ms", 5),
                                  ("last_samples", "code", "javascript"), ("last_samples", "elapsed_ms", 0),
                                  ("checks", "reopen", 144099), ("session_completion_ms", "p99", 20),
                                  ("checks", "revisit", 144100.0), ("session_completion_ms", "count", 144100.0),
                                  ("session_completion_ms", "p50", 0),
                                  ("session_completion_ms", "p50", False), ("last_samples", "slot", False),
                                  ("sampled_worker_rss_bytes", "peak", 512 * 2**20 + 1),
                                  ("sampled_worker_rss_bytes", "unavailable", False),
                                  ("sampled_worker_rss_bytes", "unavailable", 1),
                                  ("sampled_worker_rss_bytes", "samples", 10)]:
            data = self.report()
            (data[field][0] if field == "last_samples" else data[field])[key] = value
            with self.subTest(field=field, key=key), self.assertRaises(ValueError):
                verify(data, "a" * 64, 512)

    def test_hourly_release_memory_retains_extrema_and_reconciles_with_rounds(self):
        data = self.report()
        mem = data["sampled_worker_rss_bytes"]
        for i in range(data["rounds_passed"]):
            soak.record_release(mem, i * 60, 100 if i % 2 else 200)
        means = verify(data, "a" * 64, 512)["hourly_mean_release_bytes"]
        self.assertEqual(means, [150] * 23 + [151])
        bucket = mem["release_hours"][-1]
        self.assertEqual(bucket, dict(hour=24, count=61, minimum=100, maximum=200, total=9200))
        for key, value in [("count", 60), ("hour", 23), ("minimum", 0), ("maximum", 401),
                           ("total", 12200), ("total", 6100)]:
            mem["release_hours"][-1] = dict(bucket, **{key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(data, "a" * 64, 512)
        mem["release_hours"].pop()
        with self.assertRaises(ValueError):
            verify(data, "a" * 64, 512)


class UnitTests(unittest.TestCase):
    def test_failure_keeps_only_fixed_categories(self):
        raw = dict(error="script error: browser API installation timed out",
                   diagnostic=dict(code="javascript", stage="script", hint="secret"))
        reply = dict(result=dict(isError=True, structuredContent=raw))
        self.assertEqual(soak.failure(reply), dict(reason="tool", code="javascript",
                                                  stage="script", detail="install_timeout"))
        raw["error"] += " secret"
        self.assertEqual(soak.failure(reply), dict(reason="tool", code="javascript", stage="script"))
        for invalid in (dict(code="secret", stage="script"), dict(code="javascript", stage="secret"),
                        dict(code=["secret"]), "secret", None):
            raw["diagnostic"] = invalid
            self.assertEqual(soak.failure(reply), dict(reason="tool"))
        self.assertEqual(soak.failure(dict(error=dict(code=-32602, message="secret"))),
                         dict(reason="rpc", rpc_code=-32602))
        for code in ("secret", False, -1, 345678):
            self.assertEqual(soak.failure(dict(error=dict(code=code))), dict(reason="rpc"))

    def test_layout_respects_worker_and_total_caps(self):
        for count in range(1, 101):
            layout = soak.groups(count)
            self.assertEqual(sorted(i for group in layout for i in group), list(range(count)))
            self.assertTrue(all(1 <= len(group) <= 32 for group in layout))
        self.assertEqual(list(map(len, soak.groups(100))), [25] * 4)
        for flags in ("--sessions 0", "--sessions 101", "--duration-seconds 86401",
                      "--rounds 1 --duration-seconds 2", "--timeout-seconds 0", "--interval-ms 0"):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                soak.options(["--dashdom", "unused", *flags.split()])

    def test_nearest_rank_without_retaining_sample_list(self):
        self.assertEqual(soak.percentiles(Counter()), {"count": 0})
        self.assertEqual(soak.percentiles(Counter({123: 1, 1: 94, 12: 4, 30: 1})),
                         dict(count=100, p50=1, p95=12, p99=30))

    def test_identity_matters_even_with_valid_tail(self):
        value = {"url": "site/revisit/r2-s1", "status": 200, "text": "owner=r1-s1|r1-s1|r1-s1"}
        self.assertFalse(soak.valid(value, "revisit", "site", "r2-s1", "tab-1"))
        self.assertFalse(soak.valid({"closed": True, "session_id": "tab-2"},
                                    "close", "site", "r2-s1", "tab-1"))

    def test_optional_memory_budget_checks_the_sum_and_missing_samples(self):
        workers = [SimpleNamespace(proc=SimpleNamespace(pid=slot)) for slot in range(2)]
        info = dict(samples=0, unavailable=0)
        report = {"sampled_worker_rss_bytes": info}
        with patch.object(soak.sys, "platform", "linux"), patch.object(
                soak, "resident_bytes", side_effect=[700000, 700000, 700000, None, 700000, -1]):
            with self.assertRaises(MemoryError):
                soak.memory(workers, report, "last_open", 1)
            self.assertEqual(info["peak"], 1400000)
            with self.assertRaises(MemoryError):
                soak.memory(workers, report, "last_release", 1)
            with self.assertRaises(MemoryError):
                soak.memory(workers, report, "last_release", 1)
            self.assertEqual(info["unavailable"], 2)


class TinyTests(unittest.IsolatedAsyncioTestCase):
    binary = None

    def setUp(self):
        if not self.binary:
            self.skipTest("pass --dashdom for loopback checks")

    def args(self, *flags):
        return soak.options(["--dashdom", str(self.binary), "--sessions", "2", *flags])

    async def test_two_rounds_are_complete_and_portable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            args = self.args("--rounds", "2", "--checkpoint", str(path))
            report = await soak.run(args)
            self.assertEqual(report["status"], "passed", report)
            self.assertEqual(report["samples_passed"], 4)
            self.assertEqual(report["requests"], 12)
            self.assertEqual(report["peak_pending_initial_requests"], 2)
            self.assertEqual(set(report["checks"].values()), {4})
            self.assertTrue(report["clean_exit"])
            memory = report["sampled_worker_rss_bytes"]
            if not memory["unavailable"]:
                self.assertEqual(memory["release_hours"][0]["count"], 2)
            with self.assertRaises(FileExistsError):
                await soak.run(args)
            raw = path.read_text(encoding="utf-8")
            self.assertEqual(json.loads(raw), report)
            self.assertNotRegex(raw, "127[.]0[.]0[.]1|tab-0|r1-s|owner=|http:")

    async def test_two_workers_overlap_for_full_duration(self):
        with patch.object(soak, "groups", return_value=[[0], [1]]):
            report = await soak.run(self.args("--duration-seconds", "1"))
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(report["sessions_per_worker"], [1, 1])
        self.assertGreaterEqual(report["elapsed_seconds"], 1)
        self.assertEqual(report["peak_pending_initial_requests"], 2)

    async def test_fault_does_not_pass_a_partial_round(self):
        original = soak.page

        def corrupt(phase, who):
            html = original(phase, who)
            return html.replace("r1-s1", "r1-s0") if phase == "open" else html

        with patch.object(soak, "page", corrupt):
            result = await soak.run(self.args("--rounds", "3"))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["phase"], "interact")
        self.assertEqual(result["samples_failed"], 1)
        self.assertEqual(result["samples_incomplete"], 1)
        self.assertEqual(result["samples_passed"], 0)
        self.assertEqual(result["last_samples"][1]["reason"], "state")
        self.assertEqual(result["last_samples"][1]["worker"], 0)
        self.assertLessEqual(result["last_samples"][1]["batch_elapsed_ms"], result["failed_phase_ms"])
        self.assertTrue(result["clean_exit"])

    async def test_incomplete_worker_batch_stops_before_the_next_phase(self):
        batch = soak.Worker.batch

        async def missing(worker, phase, site, report):
            await batch(worker, phase, site, report)
            if phase == "revisit":
                if field == "status":
                    report["last_samples"][0]["status"] = "pending"
                else:
                    report["checks"][phase] -= 1

        for field in ("status", "counter"):
            with self.subTest(field=field), patch.object(soak.Worker, "batch", missing):
                result = await soak.run(self.args())
                self.assertEqual((result["status"], result["phase"]), ("failed", "revisit"))
                self.assertEqual(result["samples_passed"], 0)
                self.assertEqual(result["checks"]["close"], 0)
                self.assertTrue(result["clean_exit"])

    async def test_missing_release_sample_fails_even_when_all_replies_were_checked(self):
        batch = soak.Worker.batch

        async def drop_release(worker, phase, site, report):
            await batch(worker, phase, site, report)
            if phase == "release":
                report["last_samples"].pop()

        with patch.object(soak.Worker, "batch", drop_release):
            result = await soak.run(self.args())
        self.assertEqual((result["status"], result["phase"]), ("failed", "release"))
        self.assertEqual(result["checks"]["release"], 2)
        self.assertEqual(result["samples_incomplete"], 2)
        self.assertEqual(result["samples_passed"], 0)

    async def test_tool_failure_stops_at_revisit_without_disclosing_reply(self):
        receive = soak.Worker.receive

        async def tool_failure(worker):
            reply = await receive(worker)
            if reply["id"] == 7:  # two handshake replies, two opens and two clicks
                reply["result"] = dict(isError=True, structuredContent=dict(
                    error="script error: classic script 1: script execution timed out",
                    diagnostic=dict(stage="script", code="javascript", hint="secret")))
            return reply

        with patch.object(soak.Worker, "receive", tool_failure):
            result = await soak.run(self.args("--rounds", "2"))
        self.assertEqual((result["status"], result["phase"]), ("failed", "revisit"))
        self.assertEqual(result["samples_failed"], 1)
        self.assertEqual(result["last_samples"][0]["detail"], "classic_timeout")
        self.assertNotRegex(json.dumps(result), "secret|script error|r1-s|127[.]0[.]0[.]1")
        self.assertTrue(result["clean_exit"])

    async def test_cancel_keeps_incomplete_samples_and_reaps_worker(self):
        entered = asyncio.Event()

        async def stall(*_):
            entered.set()
            await asyncio.sleep(60)

        with patch.object(soak.Worker, "batch", stall):
            job = asyncio.create_task(soak.run(self.args()))
            try:
                await asyncio.wait_for(entered.wait(), 30)
            finally:
                job.cancel()
            report = await asyncio.wait_for(job, 8)
        self.assertEqual(report["status"], "interrupted")
        self.assertEqual(report["samples_incomplete"], 2)
        self.assertTrue(report["clean_exit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    options, rest = parser.parse_known_args()
    TinyTests.binary = options.dashdom
    unittest.main(argv=[sys.argv[0], *rest])
