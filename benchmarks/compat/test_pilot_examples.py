"""Reject missing and altered observations from the offline candidate checks."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pilot_examples as demo


class Examples(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in demo.SAVED.read_bytes().splitlines()]

    def replay(self, rows):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "test.jsonl"
            out.write_bytes(b"".join(map(demo.journal.encode, rows)))
            return demo.replay(out)

    def test_complete_only_and_no_live_credit(self):
        self.assertEqual(demo.replay(demo.SAVED), dict(matched=6, total=6, public_corpus_credit=0))
        with self.assertRaisesRegex(ValueError, "Missing"):
            demo.replay(demo.SAVED.with_name("examples-interrupted.jsonl"))
        for rows in (self.rows[:-1], self.rows + self.rows[1:2], self.rows[:1] + self.rows[:0:-1]):
            with self.assertRaises(ValueError):
                self.replay(rows)

    def test_retain_misses_and_require_both_modes_per_engine(self):
        for row in self.rows[1:]:
            with self.subTest(engine=row["engine"], site=row["site"]):
                observation = row["observation"]
                for field in ("after", "before", "static_sha256", "requests", "calls"):
                    previous = observation[field]
                    observation[field] = []
                    with self.assertRaises(ValueError):
                        self.replay(self.rows)
                    observation[field] = previous
                previous = observation["after"]
                observation["after"] = ["wrong answer"]
                row["outcome"] = "miss"
                self.assertEqual(self.replay(self.rows)["matched"], 5)
                observation["after"] = previous
                row["outcome"] = "scripted"

    def test_require_loopback_and_pinned_host_and_sources(self):
        for key, bad in (("sources", "different"), ("interfaces", ["lo", "eth0"]), ("uid", 0)):
            with self.assertRaises(ValueError):
                self.replay([dict(self.rows[0], **{key: bad})] + self.rows[1:])
        self.rows[0]["host"]["engines"]["chromium"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.replay(self.rows)


if __name__ == "__main__":
    unittest.main()
