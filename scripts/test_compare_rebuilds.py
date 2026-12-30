"""Checks for exact-source native rebuild comparisons."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_rebuilds import compare, load, unique

BASE = Path(__file__).resolve().parents[1] / "docs/results"


class RebuildTests(unittest.TestCase):
    def setUp(self):
        self.a = load(BASE / "rebuilds/v1.5.0/candidate.json")
        self.b = load(BASE / "v1.5.0/hosted.json")

    def test_all_published_pairs_replay_from_distinct_workflows(self):
        pairs = {p.name: p for p in (BASE / "rebuilds").glob("v*") if p.is_dir()}
        releases = {"v1.5.0", "v1.6.0", "v1.7.0", "v1.8.0", "v1.9.0", "v2.0.0", "v2.0.1"}
        self.assertTrue(releases <= pairs.keys())
        seen = set()
        for name, folder in sorted(pairs.items()):
            with self.subTest(version=name):
                candidate = load(folder / "candidate.json")
                release = load(BASE / name / "hosted.json")
                self.assertEqual("v" + candidate["version"], name)
                for build in (candidate, release):
                    self.assertNotIn(build["run"], seen)
                    seen.add(build["run"])
                self.assertEqual(compare(candidate, release), load(folder / "comparison.json"))

    def test_observed(self):
        report = compare(self.a, self.b)
        self.assertEqual(report["matches"], 4)
        self.assertEqual([r["runner"] for r in report["platforms"] if not r["same_bytes"]],
                         ["Windows x64", "Windows ARM64"])

    def test_identical_artifacts(self):
        for a, b in zip(self.a["results"], self.b["results"]):
            b["measurement"]["executable_sha256"] = a["measurement"]["executable_sha256"]
        self.assertEqual(compare(self.a, self.b)["matches"], 6)

    def test_matching_wrong_runner_labels_are_rejected(self):
        for runner, key, bad in (("Windows ARM64", "architecture", "AMD64"),
                                 ("macOS x64", "system", "Linux")):
            pair = deepcopy((self.a, self.b))
            for report in pair:
                row = next(row for row in report["results"] if row["runner"] == runner)
                row["measurement"][key] = bad
            with self.subTest(runner=runner), self.assertRaisesRegex(ValueError, runner):
                compare(*pair)

    def test_jobs_must_be_distinct_within_and_across_runs(self):
        row = self.b["results"][1]
        row["job"] = self.b["results"][0]["job"]
        with self.assertRaisesRegex(ValueError, "distinct job"):
            compare(self.a, self.b)
        reused = self.a["results"][0]["job"].rsplit("/", 1)[1]
        row["job"] = f"{self.b['run']}/job/{reused}"
        with self.assertRaisesRegex(ValueError, "separate workflow runs and jobs"):
            compare(self.a, self.b)
        row["job"] = f"{self.b['run']}/job/0{reused}"
        with self.assertRaisesRegex(ValueError, "measurement metadata"):
            compare(self.a, self.b)

    def test_identity(self):
        for key, value in (("commit", "c" * 40), ("version", "1.0.1"), ("run", self.a["run"])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(self.a, dict(self.b, **{key: value}))
        with self.assertRaises(ValueError):
            compare(self.a, self.a)
        with self.assertRaises(ValueError):
            unique([("key", 1), ("key", 2)])

    def test_inconsistent_metadata(self):
        for key, value in (("architecture", "other"), ("system", "different"),
                           ("build_label", "debug"), ("executable_sha256", "bad")):
            data = deepcopy(self.b)
            data["results"][0]["measurement"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(self.a, data)
        self.b["results"][0]["measurement"]["metrics"]["executable_bytes"] += 1
        with self.assertRaises(ValueError):
            compare(self.a, self.b)


if __name__ == "__main__":
    unittest.main()
