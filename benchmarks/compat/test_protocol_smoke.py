"""Offline regression checks for both recorded Linux loopback schedules."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import statistics
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import protocol_smoke as smoke

RESULTS = HERE.parents[1] / "docs/results/launch"
PAIR = RESULTS / "protocol"
THREE = RESULTS / "protocol-three"


def raw(directory=THREE):
    return [json.loads(line) for line in (directory / "raw.jsonl").read_bytes().splitlines()]


def replay(directory, write=False):
    with redirect_stdout(io.StringIO()):
        return smoke.render(directory, write=write)


class ProtocolSmoke(unittest.TestCase):
    def test_recorded_replays_and_independent_totals(self):
        for folder, engines in [(PAIR, ("dashdom", "lightpanda")), (THREE, smoke.ENGINES)]:
            with self.subTest(folder=folder.name):
                self.assertTrue(replay(folder))
                rows = raw(folder)
                report = smoke.summarize(rows)
                self.assertEqual(report, json.loads((folder / "report.json").read_bytes()))
                self.assertEqual(tuple(report["results"]), engines)
                if folder == THREE:
                    self.assertEqual(rows[0]["engines"]["chromium"], {
                        "version": "Chromium 156.0.8078.79", "protocol": "CDP pipe",
                        "sha256": "b1e32173f639e0eee91aae2fef4c370c623e3a26a7c9ba68a20349657ff41933"})
                else:
                    self.assertIn("chromium | Unavailable", (folder / "table.md").read_text(encoding="utf-8"))
                ElementTree.parse(folder / "correct.svg")
                for name, score in report["results"].items():
                    self.assertEqual(score["counts"], {"correct": 30})
                    self.assertTrue(score["clean_and_sampled"])
                    reads = [r for r in rows if r["kind"] == "read" and r["engine"] == name]
                    ends = [r for r in rows if r["kind"] == "end" and r["engine"] == name]
                    self.assertEqual(len(ends), 6)
                    self.assertEqual(score["hello_bytes"], sum(r["hello_bytes"] for r in ends))
                    self.assertEqual(score["peak_tree_rss_bytes"], max(r["peak_tree_rss_bytes"] for r in ends))
                    for mode, n in (("cold", 6), ("warm", 24)):
                        samples = [r for i, r in enumerate(reads) if (i % 5 == 0) == (mode == "cold")]
                        times = sorted(r["wall_ns"] for r in samples)
                        result = score[mode]
                        self.assertEqual(result["n"], n)
                        self.assertEqual(len(times), n)
                        self.assertAlmostEqual(result["median_ms"], statistics.median(times) / 1e6)
                        # Nearest rank p95 is the maximum for six samples and second highest for 24.
                        self.assertEqual(result["p95_ms"], times[-1 if n == 6 else -2] / 1e6)
                        self.assertAlmostEqual(result["tasks_per_active_s"], n * 1e9 / sum(times))
                        self.assertEqual(result["response_bytes"], sum(r["response_bytes"] for r in samples))
                        calls = {"dashdom": 2 * n, "lightpanda": n, "chromium": None}
                        self.assertEqual(result["mcp_calls"], calls[name])

    def test_missing_sample_reordered_launch_and_trailing_evidence(self):
        rows = raw()
        for index in (0, 1, 2, 4, 7, 8, len(rows) - 1):
            with self.subTest(index=index), self.assertRaises(ValueError):
                smoke.summarize(rows[:index] + rows[index + 1:])
        for invalid in ([], rows[:-4], rows + [None], rows + [rows[-1]],
                        rows[:2] + [rows[2]] + rows[2:], rows[:1] + rows[8:15] + rows[1:8] + rows[15:]):
            with self.assertRaises(ValueError):
                smoke.summarize(invalid)

    def test_mismatched_schedule_and_protocol(self):
        original = raw()
        for field, value in (("blocks", True), ("warm", 5), ("concurrency", 2), ("deadline_s", 9),
                             ("sample_ms", 1), ("logical_cpus", 0), ("cpu", ""), ("started", "yesterday")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                smoke.summarize([{**original[0], field: value}, *original[1:]])
        for engine, field, value in (("dashdom", "sha256", "f" * 64), ("lightpanda", "version", "unknown"),
                                     ("chromium", "protocol", "MCP"), ("chromium", "sha256", "unpinned")):
            rows = deepcopy(original)
            rows[0]["engines"][engine][field] = value
            with self.subTest(engine=engine, field=field), self.assertRaises(ValueError):
                smoke.summarize(rows)

    def test_answer_commands_requests_and_process_metrics(self):
        original = raw()
        # In block zero, rows 2, 9 and 16 are the cold reads. Row 7 closes DashDOM.
        for index, field, value in (
            (2, "answer_sha256", original[3]["answer_sha256"]), (2, "input_sha256", "0" * 64),
            (2, "requests", 2), (2, "task_ns", 0), (2, "wall_ns", original[2]["task_ns"]),
            (3, "task_ns", 1), (3, "response_bytes", 0), (3, "response_bytes", True),
            (3, "wall_ns", 11_000_000_000), (3, "commands", 1), (9, "mcp_calls", True),
            (16, "mcp_calls", 2), (16, "commands", 1), (7, "memory_samples", -1),
            (7, "startup_ns", 0), (7, "peak_tree_rss_bytes", -1), (7, "hello_bytes", -1),
            (7, "clean", 1), (3, "status", "timeout"), (2, "status", "unavailable"),
        ):
            with self.subTest(index=index, field=field, value=value), self.assertRaises(ValueError):
                rows = deepcopy(original)
                rows[index][field] = value
                smoke.summarize(rows)

    def test_miss_and_measured_timeout_preserve_counts_and_hide_timings(self):
        rows = raw()
        rows[2].update(status="miss", answer_sha256="a" * 64)
        rows[3].update(status="timeout", task_ns=10_000_000_001, wall_ns=10_000_000_001)
        results = smoke.summarize(rows)["results"]
        self.assertEqual(results["dashdom"], {
            "counts": {"correct": 28, "timeout": 1, "miss": 1}, "total": 30, "clean_and_sampled": True})
        self.assertIn("warm", results["chromium"])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "raw.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="ascii")
            self.assertFalse(replay(root, write=True))
            self.assertFalse(replay(root))
            self.assertIn("| dashdom | 28/30 | — |", (root / "table.md").read_text(encoding="utf-8"))
            self.assertIn("28/30", (root / "correct.svg").read_text(encoding="utf-8"))

    def test_worker_failure_cannot_omit_or_retry_unavailable_reads(self):
        for first in ("failed", "timeout"):
            rows = raw()
            for i in range(5):
                rows[i + 2] = dict(kind="read", engine="dashdom", index=i, status=first if not i else "unavailable")
            rows[7].update(peak_tree_rss_bytes=0, memory_samples=0, startup_ns=None, hello_bytes=None, clean=False)
            self.assertEqual(smoke.summarize(rows)["results"]["dashdom"], {
                "counts": {"correct": 25, first: 1, "unavailable": 4}, "total": 30, "clean_and_sampled": False})
            with self.assertRaises(ValueError):
                smoke.summarize(rows[:4] + rows[5:])
            rows[4] = raw()[4]
            with self.assertRaises(ValueError):
                smoke.summarize(rows)

    def test_unclean_or_unsampled_process_has_no_performance_summary(self):
        for key, value in (("clean", False), ("memory_samples", 0), ("peak_tree_rss_bytes", 0)):
            rows = raw()
            rows[7][key] = value
            self.assertEqual(smoke.summarize(rows)["results"]["dashdom"],
                             dict(total=30, counts={"correct": 30}, clean_and_sampled=False))

    def test_tampered_reports_and_ambiguous_raw_fields(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("raw.jsonl", "report.json", "table.md", "correct.svg"):
                (root / name).write_bytes((THREE / name).read_bytes())
            for name, value in (("report.json", "3540"), ("table.md", "30/30"), ("correct.svg", "30/30")):
                path = root / name
                original = path.read_text(encoding="utf-8")
                path.write_text(original.replace(value, "999", 1), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Report differs"):
                    replay(root)
                path.write_text(original, encoding="utf-8")
            path = root / "raw.jsonl"
            data = path.read_bytes().replace(b'"requests":1', b'"requests":2,"requests":1', 1)
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "Duplicate field"):
                replay(root)


if __name__ == "__main__":
    unittest.main()
