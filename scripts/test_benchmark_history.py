"""Offline checks for the benchmark history and its two measurement scopes."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_history as bench


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Replay all compressed, checked-in observations once for this suite.
        cls.data = bench.history()

    def test_builds_are_ordered_and_ratios_use_the_same_run(self):
        builds = self.data["builds"]
        self.assertEqual([row["key"] for row in builds[:5]],
                         ["5fd2016", "cf23c3d", "20b7a85", "1638528", "5c0e7ed"])
        for row in builds:
            self.assertTrue(row["link"].startswith(bench.COMMIT + row["key"]))
            self.assertEqual((row["blocks"], row["tasks_per_block"]), (80, 20))
            report = json.loads((bench.ROOT / "docs" / row["source"]).read_bytes())
            memory = json.loads((bench.ROOT / "docs" / row["memory_source"]).read_bytes())
            self.assertEqual([b["key"] for b in row["browsers"]], list(bench.ENGINES))
            for browser in row["browsers"]:
                engine = browser["key"]
                block = report["results"][engine]["block"]
                self.assertEqual(browser["median_ms"], block["median_ms"])
                self.assertEqual(browser["p95_ms"], block["p95_ms"])
                self.assertEqual(browser["ratio"], block["median_ms"] /
                                 report["results"]["dashdom"]["block"]["median_ms"])
                self.assertEqual(browser["peak_private_bytes"], memory["peak_private_bytes"].get(engine))
                self.assertNotIn("startup_median_ms", browser)

    def test_hosted_samples_keep_platform_and_units(self):
        releases = self.data["releases"]
        self.assertEqual([row["key"] for row in releases[:8]],
                         ["0.7.0", "0.8.0", "0.9.0", "1.0.0", "1.1.0", "1.2.1", "1.3.0", "1.4.0"])
        for row in releases:
            report = json.loads((bench.ROOT / "docs" / row["source"]).read_bytes())
            self.assertEqual((row["samples"], row["idle_delay_ms"], row["pages_loaded"]), (5, 200, 0))
            self.assertEqual([r["runner"] for r in row["runners"]], list(bench.render_hosted.PLATFORMS))
            measurements = {r["job"]: r["measurement"] for r in report["results"]}
            for runner in row["runners"]:
                m = measurements[runner["job"]]
                self.assertEqual(runner["idle_metric"], m["idle_metric"])
                self.assertEqual(runner["release_target"] is None, runner["runner"] == "Windows ARM64")
                self.assertNotIn("ratio", runner)
                for key in ("startup_median_ms", "idle_resident_median_bytes", "executable_bytes"):
                    self.assertEqual(runner[key], m["metrics"][key])
                self.assertEqual(runner["startup_p95_ms"], max(s["startup_ns"] for s in m["samples"]) / 1e6)
                self.assertEqual(runner["idle_resident_p95_bytes"],
                                 max(s["idle_resident_bytes"] for s in m["samples"]))

    def test_modified_timing_summary_fails_raw_replay(self):
        original = bench.RESULTS / "engine-5fd2016"
        with TemporaryDirectory() as directory:
            folder = Path(directory) / original.name
            (folder / "timing").mkdir(parents=True)
            for name in ("README.md", "timing/raw.jsonl.gz"):
                copyfile(original / name, folder / name)
            report = json.loads((original / "timing/report.json").read_bytes())
            report["results"]["dashdom"]["block"]["p95_ms"] += 1
            (folder / "timing/report.json").write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Timing summary differs"):
                bench.build(folder)

    def test_mislabeled_and_incomplete_launch_data_fail(self):
        original = (bench.RESULTS / "v0.7.0/hosted.json").read_bytes()
        with TemporaryDirectory() as directory:
            folder = Path(directory) / "v0.7.0"
            folder.mkdir()
            for change in [
                lambda d: d.update(version="1.0.0"),
                lambda d: d["results"].pop(),
                lambda d: d["results"][4].update(runner="Intel Mac"),
                lambda d: d["results"][1].update(job=d["results"][0]["job"]),
                lambda d: d["results"][0]["measurement"].update(architecture="aarch64"),
                lambda d: d["results"][0]["measurement"]["samples"].pop(),
                lambda d: d["results"][0]["measurement"]["metrics"].update(startup_median_ms=1),
                lambda d: d["results"][0]["measurement"]["metrics"].update(executable_bytes=-1),
            ]:
                data = json.loads(original)
                change(data)
                (folder / "hosted.json").write_text(json.dumps(data), encoding="utf-8")
                with self.subTest(change=change), self.assertRaises(ValueError):
                    bench.release(folder)

    def test_compact_export_and_check(self):
        with patch.object(bench, "history", return_value=self.data), TemporaryDirectory() as directory:
            output = StringIO()
            with redirect_stdout(output):
                bench.main([])
            text = output.getvalue()
            self.assertEqual(len(text.splitlines()), 1)
            self.assertEqual(json.loads(text), self.data)
            self.assertNotIn(str(bench.ROOT), text)
            self.assertNotIn("\\", text)
            self.assertNotIn("file://", text)
            export = Path(directory) / "history.json"
            export.write_text(text, encoding="utf-8", newline="\r\n")
            bench.main(["--check", str(export)])
            export.write_text("{}", encoding="utf-8")
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                bench.main(["--check", str(export)])
            self.assertNotEqual(error.exception.code, 0)
            self.assertEqual(export.read_text(encoding="utf-8"), "{}")


if __name__ == "__main__":
    unittest.main()
