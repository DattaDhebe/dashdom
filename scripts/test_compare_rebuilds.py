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

    def test_observed(self):
        report = compare(self.a, self.b)
        self.assertEqual(report["matches"], 4)
        self.assertEqual([r["runner"] for r in report["platforms"] if not r["same_bytes"]],
                         ["Windows x64", "Windows ARM64"])

    def test_identical_artifacts(self):
        for a, b in zip(self.a["results"], self.b["results"]):
            b["measurement"]["executable_sha256"] = a["measurement"]["executable_sha256"]
        self.assertEqual(compare(self.a, self.b)["matches"], 6)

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
