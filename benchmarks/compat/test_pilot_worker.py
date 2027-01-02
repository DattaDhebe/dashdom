"""Recheck the actual isolated workers without launching a browser or opening a socket."""
from io import BytesIO
import json
from pathlib import Path
from queue import Queue
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pilot_worker as w

SAVED = w.pilot.RESULTS / "launch/pilot-control"
FIRST = SAVED / "workers.jsonl"
SECOND = SAVED / "workers-diagnostics.jsonl"


class OfflineWorker(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in SECOND.read_bytes().splitlines()]
        self.output = Path(self.enterContext(TemporaryDirectory())) / "phases.jsonl"

    def check(self, rows=None):
        self.output.write_bytes(b"".join(w.journal.encode(r) for r in (rows or self.rows)))
        return w.replay(self.output)

    def test_original_observations_are_unchanged(self):
        for path, expected in (
            (FIRST, "49eb5e7fd72de8319e410469d27d8b51771bd05f4e8c4cf45a7820c112b72a0e"),
            (SECOND, "dcdc0a70b8d239f7cf67f24996822788b4ac65363bdfbce23865139d232fd2ac"),
        ):
            self.assertEqual(w.smoke.digest(path.read_bytes()), expected)

    def test_outcomes_and_first_attempts(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")), \
                patch("subprocess.Popen", side_effect=AssertionError("external worker")):
            first, second = map(w.replay, (FIRST, SECOND))
        self.assertEqual([first["matched"], second["matched"]], [11, 12])
        self.assertEqual(first["host_sha256"], second["host_sha256"])
        for report in (first, second):
            self.assertEqual((report["total"], report["public_corpus_credit"]), (12, 0))
            self.assertTrue(report["timing_withheld"])
            self.assertNotIn("ticket", report)
            self.assertNotIn("cold", report)
            self.assertEqual([row["outcome"] for row in report["checks"][:9]],
                             ["pass"] * 3 + ["control"] * 3 + ["requests"] * 3)
        self.assertEqual(first["checks"][9]["outcome"], "failed")
        self.assertEqual([row["outcome"] for row in second["checks"][9:]], ["script_error"] * 3)

    def test_only_the_scripted_read_is_measured(self):
        reads = self.check()["checks"][:3]
        self.assertEqual(len({r["input_sha256"] for r in reads}), 1)
        for index, row in enumerate(reads):
            static, scripted = self.rows[2 * index + 1:2 * index + 3]
            self.assertEqual(static["texts"], ["Loading"])
            self.assertEqual(scripted["texts"], ["G24"])
            self.assertEqual(len(row["inputs"]["responses"]), 2)
            self.assertEqual(row["inputs"]["responses"][0], row["inputs"]["static_sha256"])
            self.assertEqual(row["metrics"]["mcp_calls"], None if index == 2 else 2)
            self.assertEqual(row["metrics"]["calls"], scripted["calls"])
            for key in ("wall_ns", "startup_ns", "quiet_ns", "handshake_bytes",
                        "peak_tree_rss_bytes", "memory_samples", "response_bytes"):
                self.assertEqual(row["metrics"][key], scripted[key])
                self.assertGreater(row["metrics"][key], 0)
            self.assertGreater(scripted["wall_ns"], scripted["startup_ns"])
            self.assertGreaterEqual(scripted["quiet_ns"], 300_000_000)

    def test_missing_reordered_and_falsely_registered(self):
        for data in (self.rows[:-1], self.rows + self.rows[-2:],
                     [self.rows[0], self.rows[2], self.rows[1], *self.rows[3:]]):
            with self.assertRaises(ValueError):
                self.check(data)
        for key, value in (("interfaces", ["lo", "eth0"]), ("uid", 0),
                           ("public_corpus_credit", 1), ("ticket", "test"), ("plan", {})):
            with self.assertRaises(ValueError):
                self.check([dict(self.rows[0], **{key: value}), *self.rows[1:]])

    def test_trace_and_control_mismatches(self):
        page, script = self.rows[2]["requests"]
        for trace in ([page], [script, page], [page, w.DENIED], [page, script, script],
                      [page, ["/task.js", page[1]]]):
            self.rows[2]["requests"] = trace
            self.assertEqual(self.check()["checks"][0]["outcome"], "requests")
        self.rows[2]["requests"] = [page, script]
        self.rows[1]["requests"].append(script)
        self.assertEqual(self.check()["checks"][0]["outcome"], "requests")
        self.rows[1]["requests"].pop()
        for values in ([], ["G24"], ["Loading", "Loading"]):
            self.rows[1]["texts"] = values
            self.assertEqual(self.check()["checks"][0]["outcome"], "wrong_initial_state")

    def test_read_limits_and_failures(self):
        sample = self.rows[2]
        for key, value, reason in (("quiet_ns", 299_999_999, "unsettled"), ("clean", False, "incomplete"),
                                   ("memory_samples", 0, "incomplete"), ("response_bytes", 0, "incomplete"),
                                   ("status", "timeout", "timeout"), ("texts", [], "miss"),
                                   ("script_error", True, "script_error")):
            data = self.check([*self.rows[:2], dict(sample, **{key: value}), *self.rows[3:]])
            self.assertEqual(data["checks"][0]["outcome"], reason)
            self.assertTrue(data["timing_withheld"])
        for key, value in (("clean", 1), ("memory_samples", 10000), ("response_bytes", True),
                           ("startup_ns", sample["wall_ns"] + 1), ("document_sha256", w.SCRIPT[1]),
                           ("start", self.rows[1]["start"]), ("calls", ["tools/list", *sample["calls"]])):
            with self.assertRaises(ValueError):
                self.check([*self.rows[:2], dict(sample, **{key: value}), *self.rows[3:]])

    def test_only_typed_javascript_failure_sets_the_flag(self):
        for code, stage, expected in (("javascript", "script", True), ("javascript", "network", False),
                                      ("timeout", "script", False)):
            worker = w.DashDOM.__new__(w.DashDOM)
            info = dict(diagnostic=dict(code=code, stage=stage), error="private")
            line = w.journal.encode(dict(result=dict(isError=True, structuredContent=info)))
            worker.proc, worker.replies = SimpleNamespace(stdout=BytesIO(line)), Queue()
            worker.read()
            self.assertIs(worker.error, expected)
            self.assertEqual(worker.replies.get_nowait(), line)
            self.assertIsNone(worker.replies.get_nowait())

    def test_refuse_networked_collectors_before_probing(self):
        with patch.object(sys, "platform", "linux"), patch.object(w.socket, "if_nameindex",
                create=True, return_value=[(1, "lo"), (2, "eth0")]), patch.object(w.journal, "inspect_host") as probe:
            with self.assertRaisesRegex(ValueError, "disconnected"):
                w.collect({}, "host", self.output)
            probe.assert_not_called()
            self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
