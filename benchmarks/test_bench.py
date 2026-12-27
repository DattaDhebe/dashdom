"""Test-only numbers exercise gates. No generated observations are persisted."""

from collections import Counter
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_client import LP_SHA256, PROTOCOL, TIMEOUT_MS, lightpanda, usage
from report import analyze, interval, percentile, required_calls, valid
from workload import BLOCKS, ENGINES, FROZEN_SHA256, GROUPS, SEEDS, TASKS, Site, case, schedule


def synthetic_run():
    yield dict(kind="meta", mode="compare", system="Linux", arch="x86_64", workload=FROZEN_SHA256,
               seeds=SEEDS, cache="no-store", retries=0, timeout_ms=TIMEOUT_MS,
               limits={"cpu.max": "200000 100000", "memory.max": "2147483648"},
               binaries={"dashdom": {}, "lightpanda": {"sha256": LP_SHA256}})
    for trial, seed in enumerate(SEEDS, 1):
        for engine in ENGINES:
            yield dict(kind="start", trial=trial, engine=engine, slot=0, protocol=PROTOCOL, cold_ns=1)
        for block, order, batch in schedule(seed):
            for engine in order:
                for task in batch:
                    yield dict(kind="sample", trial=trial, block=block, **observation(task, engine))
        for engine in ENGINES:
            yield dict(kind="stop", trial=trial, engine=engine, slot=0, clean=True)
    for engine in ENGINES:
        for slot in range(2):
            yield dict(kind="start", trial="parallel", engine=engine, slot=slot, protocol=PROTOCOL, cold_ns=1)
        for phase, seed in zip(("warm", "measured"), SEEDS):
            for slot in range(2):
                for task in next(schedule(seed))[2]:
                    yield dict(kind="parallel", slot=slot, phase=phase, **observation(task, engine))
            yield dict(kind="wall", phase=phase, engine=engine, elapsed_ns=10000)
        for slot in range(2):
            yield dict(kind="stop", trial="parallel", engine=engine, slot=slot, clean=True)
    yield dict(kind="complete")


def observation(task, engine):
    return dict(name=task.name, seed=task.seed, engine=engine, answer=task.answer,
                requests=[task.prefix] + [task.prefix + k for k in task.routes if k],
                elapsed_ns=80 if engine == "dashdom" else 100, calls=required_calls(task, engine),
                error=None, timeout=False, response_bytes=1, cpu_s=0, peak_kib=1)


class WorkloadTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform in ("win32", "linux"), "no resource adapter on this OS")
    def test_child_cpu_and_peak_working_set(self):
        program = """
import sys, time
data = bytearray(8 * 1024 * 1024)
data[::4096] = bytes([1]) * 2048
while time.process_time() < .05:
    sum(range(10000))
print("ready", flush=True)
sys.stdin.read()
"""
        with subprocess.Popen([sys.executable, "-B", "-c", program],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            try:
                self.assertTrue(child.stdout.readline())
                cpu, peak_kib = usage(child.pid)
                self.assertGreater(cpu, 0)
                self.assertGreaterEqual(peak_kib, 8192)
                self.assertGreaterEqual(usage(child.pid)[0], cpu)
            finally:
                child.communicate(timeout=5)

    def test_balanced_and_reproducible(self):
        self.assertEqual(len(TASKS), 20)
        self.assertEqual(Counter(TASKS.values()), dict.fromkeys(GROUPS, 4))
        for seed in SEEDS:
            plans = list(schedule(seed))
            self.assertEqual(plans, list(schedule(seed)))
            self.assertEqual(len(plans), BLOCKS + 1)
            self.assertEqual(Counter(order[0] for _, order, _ in plans[1:]), dict.fromkeys(ENGINES, 20))
            for _, _, tasks in plans:
                self.assertCountEqual([task.name for task in tasks], TASKS.keys())

    def test_oracle_requires_exactly_one_submission_and_both_responses(self):
        task = case("platform", 123456789)
        with Site() as site:
            site.install(task)
            with closing(HTTPConnection("127.0.0.1", site.server_port, timeout=2)) as client:
                for path in ("", "submit?q=linux", "rate"):
                    client.request("GET", task.prefix + path)
                    response = client.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader("Cache-Control"), "no-store")
                    response.read()
            self.assertTrue(task.correct(task.answer, site.requests))
            self.assertFalse(task.correct(task.answer, site.requests[:2]))
            self.assertFalse(task.correct(task.answer, site.requests + [site.requests[1]]))
            self.assertFalse(task.correct("wrong", site.requests))

    def test_lightpanda_uses_one_call_without_the_answer(self):
        for name in TASKS:
            task = case(name, 100025678)
            calls = []

            def call(method, **args):
                calls.append(method)
                if task.fields:
                    self.assertNotIn(task.answer, args["script"])
                    self.assertIn("page.click", args["script"])
                return {"answer": "received"}

            self.assertEqual(lightpanda(call, task, "http://127.0.0.1/"), "received")
            self.assertEqual(len(calls), 1)

    def test_statistics(self):
        self.assertEqual(percentile(list(range(1, 21)), .95), 19)
        self.assertEqual(interval([.75] * 40, 123), [.75, .75])
        self.assertGreater(interval([.75] * 22 + [.90] * 18, 123)[1], .8)

    def test_gate_rechecks_correctness_and_completeness(self):
        events = list(synthetic_run())
        self.assertTrue(analyze(events)["accepted"])
        sample = next(e for e in events if e["kind"] == "sample" and e["trial"] == 2)
        sample["answer"] = "partial"
        self.assertFalse(analyze(events)["accepted"])
        events.remove(sample)
        with self.assertRaises(ValueError):
            analyze(events)
        with self.assertRaises(ValueError):
            analyze(events[:-1])

    def test_tool_sequence_and_deadline(self):
        row = observation(case("combined", 123456789), "dashdom")
        row["calls"].append("dashdom_wait")
        self.assertTrue(valid(row))
        row["calls"].insert(-1, "dashdom_click")
        self.assertFalse(valid(row))
        row = observation(case("chain", 123456789), "lightpanda")
        row["elapsed_ns"] = 5_000_000_001
        self.assertFalse(valid(row))

    def test_invalid_resource_data_and_protocol_are_rejected(self):
        events = list(synthetic_run())
        sample = next(e for e in events if e["kind"] == "sample")
        for item, key, bad in ((sample, "peak_kib", -1), (sample, "cpu_s", float("nan")),
                               (events[0], "retries", 1), (events[1], "protocol", "unknown")):
            original = item[key]
            item[key] = bad
            with self.assertRaises(ValueError):
                analyze(events)
            item[key] = original
        events.insert(-1, {"kind": "abort"})
        with self.assertRaises(ValueError):
            analyze(events)

    def test_group_p95_can_veto_passing_median(self):
        events = list(synthetic_run())
        for e in events:
            if e["kind"] == "sample" and e["engine"] == "dashdom":
                e["elapsed_ns"] = 106 if TASKS[e["name"]] == "forms" else 50
        report = analyze(events)
        self.assertTrue(report["correct"])
        self.assertLess(report["trials"][0]["ci95"][1], .8)
        self.assertFalse(report["accepted"])


if __name__ == "__main__":
    unittest.main()
