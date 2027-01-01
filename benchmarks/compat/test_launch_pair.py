"""Test both the archived inputs and the pass criteria with changed observations."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch_pair as pair


class PairedRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.smoke = pair.read(pair.SAVED, "smoke")
        cls.paired = pair.read(pair.SAVED, "paired")

    def test_both_trials_and_counts(self):
        report = pair.replay()
        self.assertTrue(report["accepted"])
        self.assertEqual(len(report["trials"]), 2)
        for trial in report["trials"]:
            self.assertLessEqual(trial["ci95"][1], .80)
            self.assertEqual(len(trial["p95_checks"]), 5)
            self.assertTrue(all(trial["p95_checks"].values()))
            for engine, values in trial["engines"].items():
                self.assertEqual(values["successes"], 800)
                self.assertEqual(values["mcp_calls"], 1800 if engine == "dashdom" else 800)
                self.assertNotIn("estimated_tokens", values)

    def test_wrong_release_missing_worker_and_missing_sample(self):
        data = deepcopy(self.paired)
        data[0]["binaries"]["dashdom"]["sha256"] = "0" * 64
        for changed in (data, self.paired[:1] + self.paired[2:], self.paired[:3] + self.paired[4:]):
            with self.assertRaises(ValueError):
                pair.derive(self.smoke, changed)

    def test_miss_warmup_and_exit_withhold_claim(self):
        for source, kind in (("smoke", "sample"), ("paired", "sample"), ("paired", "stop")):
            inputs = dict(smoke=deepcopy(self.smoke), paired=deepcopy(self.paired))
            row = next(item for item in inputs[source] if item["kind"] == kind)
            if kind == "sample":
                row["error"] = "fixture miss"
            else:
                row["clean"] = False
            result = pair.derive(**inputs)
            self.assertFalse(result["accepted"])
            self.assertIn("Comparison withheld", pair.table(result))
            self.assertNotIn("Less time", pair.table(result))

    def test_second_trial_group_can_veto_fast_median(self):
        data = deepcopy(self.paired)
        for row in data:
            if (row["kind"] == "sample" and row["trial"] == 2
                    and row["engine"] == "dashdom" and 0 < row["block"] < 6):
                row["elapsed_ns"] = 100_000_000
        result = pair.derive(self.smoke, data)
        self.assertTrue(result["trials"][0]["passed"])
        self.assertLess(result["trials"][1]["ci95"][1], .8)
        self.assertFalse(any(result["trials"][1]["p95_checks"].values()))
        self.assertFalse(result["accepted"])

    def test_changed_raw_stream_rejected(self):
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "paired"
            dest.mkdir()
            (dest / "raw.jsonl").write_bytes(b'{}\n')
            with self.assertRaisesRegex(ValueError, "first attempts changed"):
                pair.read(Path(tmp), "paired")


if __name__ == "__main__":
    unittest.main()
