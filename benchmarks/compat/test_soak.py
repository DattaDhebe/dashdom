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


class UnitTests(unittest.TestCase):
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
                soak, "resident_bytes", side_effect=[700000, 700000, 700000, None]):
            with self.assertRaises(MemoryError):
                soak.memory(workers, report, "last_open", 1)
            self.assertEqual(info["peak"], 1400000)
            with self.assertRaises(MemoryError):
                soak.memory(workers, report, "last_release", 1)
            self.assertEqual(info["unavailable"], 1)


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
