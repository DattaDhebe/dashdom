"""Replay measured requests without starting a browser or visiting a study site."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pilot_paced as p

FILE = p.pilot.RESULTS / "launch/pilot-control/paced.jsonl"


class Paced(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in FILE.read_bytes().splitlines()]
        self.dest = Path(self.enterContext(TemporaryDirectory())) / "paced.jsonl"

    def replay(self, rows=None):
        self.dest.write_bytes(b"".join(map(p.worker.journal.encode, self.rows if rows is None else rows)))
        return p.replay(self.dest)

    def test_same_anonymous_inputs_and_timed_reads_for_three_workers(self):
        self.assertEqual(p.smoke.digest(FILE.read_bytes()),
                         "38cfd764347c60564f4ffb6206953a06cd736b1446d0c4f79b7f7f13d31706fe")
        with patch("socket.socket.connect", side_effect=AssertionError("network")), \
                patch("subprocess.Popen", side_effect=AssertionError("worker")):
            result = p.replay(FILE)
        self.assertEqual((result["matched"], result["total"], result["public_corpus_credit"]), (12, 12, 0))
        self.assertTrue(result["timing_withheld"])
        self.assertNotIn("cold", result)
        for i, (case, expected) in enumerate(p.EXPECTED.items()):
            checks = result["checks"][3*i:3*i+3]
            self.assertEqual([row["outcome"] for row in checks], [expected] * 3)
            self.assertEqual(len({row["input_sha256"] for row in checks}), 1)
            for row in checks:
                self.assertNotIn("ticket", row)
                trace = row["inputs"]
                self.assertEqual(trace["responses"][0], trace["static_sha256"])
                self.assertEqual([g["kind"] for g in trace["gaps"]],
                                 ["document", "script"] if case == "external" else ["document"])
                for gap in trace["gaps"]:
                    self.assertGreaterEqual(gap["waited_ns"], gap["minimum_ns"])
                    self.assertEqual(gap["minimum_ns"], 2_500_000_000)
                if case == "denied":
                    self.assertEqual(row["observation"], {"result": "denied"})
                if case == "external":
                    self.assertGreaterEqual(row["metrics"]["quiet_ns"], 300_000_000)

    def test_no_missing_or_overlapping_attempts_or_forged_study_results(self):
        for rows in (self.rows[:-1], self.rows + self.rows[-4:], self.rows[:1] + self.rows[5:9] + self.rows[1:5]
                     + self.rows[9:], [dict(self.rows[0], public_corpus_credit=1), *self.rows[1:]],
                     [dict(self.rows[0], rules_sha256="a"*64), *self.rows[1:]]):
            with self.assertRaises(ValueError):
                self.replay(rows)
        self.rows[5]["start"] = self.rows[1]["start"]
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            self.replay()

    def test_counterfeit_or_insufficient_wait(self):
        gap = self.rows[4]["gaps"][1]
        gap["waited_ns"] = 2_499_999_999
        report = self.replay()
        self.assertEqual((report["checks"][0]["outcome"], report["matched"]), ("request_pacing", 11))
        for key, invalid in (("kind", "fetch"), ("minimum_ns", 2_000_000_000),
                             ("waited_ns", 80_000_000_000), ("url", "raw")):
            with self.subTest(key=key), patch.dict(gap, {key: invalid}), self.assertRaises(ValueError):
                self.replay()
        self.rows[3].update(wall_ns=600_000_000, memory_samples=10)
        with self.assertRaisesRegex(ValueError, "Script delay"):
            self.replay()

    def test_first_attempt_loses_credit_on_timeout_or_input_change(self):
        with patch.dict(self.rows[3], {"status": "timeout"}):
            self.assertEqual(self.replay()["checks"][0]["outcome"], "timeout")
        with patch.dict(self.rows[3], {"quiet_ns": 299_999_999}):
            self.assertEqual(self.replay()["checks"][0]["decision"], "unsettled")
        with patch.dict(self.rows[-2], {"clean": False}):
            self.assertFalse(self.replay()["checks"][-1]["matched"])
        for change in (dict(denials=True), dict(denials=1), dict(responses=["0"*64]),
                       dict(gaps=[]), dict(ticket="not-a-study"), dict(responses=[])):
            with patch.dict(self.rows[4], change), self.assertRaises(ValueError):
                self.replay()

    def test_guard_precedes_host_probe(self):
        with patch.object(sys, "platform", "linux"), \
                patch.object(p.socket, "if_nameindex", create=True, return_value=[(1, "lo"), (2, "eth0")]), \
                patch.object(p.worker.journal, "inspect_host") as probe, self.assertRaisesRegex(ValueError, "disconnected"):
            p.collect({}, "fixture", self.dest)
        probe.assert_not_called()
        self.assertFalse(self.dest.exists())

    def test_no_backend_contact_for_a_denied_fixture(self):
        # Only the fixture's document is loaded, even when the page attempts
        # a second read. Never sleep or contact a resolver in this unit test.
        with patch.object(p.reference.collect, "resolve", side_effect=AssertionError("DNS")), \
                patch.object(p.reference, "request", side_effect=AssertionError("network")), \
                patch.object(p.time, "sleep"), patch.object(p.time, "monotonic_ns",
                side_effect=[1, 2_500_000_001, 2_500_000_002]):
            broker = p.Fixture("denied", p.time.perf_counter_ns() + 80_000_000_000)
            self.assertEqual(broker.serve("/denied")[-1], 403)
            self.assertEqual(broker.denials, 1)
            self.assertEqual(broker.responses, [p.smoke.digest(p.lp.source("denied"))])

    def test_early_failure_keeps_initialization_outside_task_bytes(self):
        worker = Mock(proc=SimpleNamespace(pid=1), calls=["Browser.getVersion"], bytes=200, error=False)
        worker.handshake.side_effect = RuntimeError("unavailable")
        worker.close.return_value = True
        with patch.object(p.worker, "Chromium", return_value=worker), \
                patch.object(p.smoke, "Memory") as memory:
            memory.return_value.finish.return_value = (0, 0)
            phase = p.worker.run_phase(None, "chromium", b"", False)
        self.assertEqual((phase["calls"], phase["response_bytes"], phase["handshake_bytes"]), ([], 0, 200))
        self.assertEqual(phase["startup_ns"], phase["wall_ns"])
        self.assertEqual(phase["status"], "failed")
        with patch.object(p.worker, "Chromium") as factory:
            phase = p.worker.run_phase(None, "chromium", b"", True, deadline_ns=0)
        factory.assert_not_called()
        self.assertEqual(phase["status"], "timeout")

    def test_pending_delivery_cannot_disappear_at_the_answer(self):
        admitted, finish = Event(), Event()

        def blocked(path):
            admitted.set()
            finish.wait(5)
            return p.lp.SET.encode(), "text/javascript", 200

        def consume(port):
            client = HTTPConnection("127.0.0.1", port, timeout=6)
            try:
                client.request("GET", "/task.js")
                client.getresponse().read()
            finally:
                client.close()

        with p.lp.fixture(b"", resource=blocked) as (origin, trace):
            client = Thread(target=consume, args=(int(origin.rsplit(":", 1)[1]),))
            client.start()
            try:
                self.assertTrue(admitted.wait(3))
                self.assertEqual(trace[0][1], "denied")
                answer = p.time.monotonic_ns()
            finally:
                finish.set()
                client.join(timeout=8)
        self.assertFalse(client.is_alive())
        self.assertEqual(trace[0][1], "/task.js")
        self.assertGreaterEqual(trace[0][0], answer)


if __name__ == "__main__":
    unittest.main()
