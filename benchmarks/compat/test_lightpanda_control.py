"""Offline checks of the unscored Lightpanda rehearsals."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lightpanda_control as control

FILE = HERE.parents[1] / "docs/results/launch/pilot-control/controls.jsonl"


class Controls(unittest.TestCase):
    def setUp(self):
        self.header, *self.rows = [json.loads(line) for line in FILE.read_bytes().splitlines()]

    def test_rehearsal_and_quiet_window(self):
        result = control.check(FILE)
        self.assertEqual((result["matched"], result["total"], result["public_corpus_credit"]), (8, 8, 0))
        delayed = self.rows[1]
        self.assertGreater(delayed["mutations"], 0)
        for field in ("window_ns", "network_quiet_ns"):
            self.assertEqual(control.classify(dict(delayed, **{field: 299_999_999})), "unsettled")
        self.assertNotEqual(control.classify(dict(delayed, mutations=0)), "scripted")

    def test_console_alone_misses_two_distinct_failures(self):
        for row in self.rows[5:7]:
            self.assertTrue(row["console_empty"])
            self.assertEqual(row["after"], ["G24"])
            self.assertEqual(control.classify(row), "script_error")
            self.assertEqual(control.classify(dict(row, log_truncated=True)), "incomplete")

    def test_denied_and_changed_input(self):
        denied = self.rows[-1]
        self.assertEqual(control.classify(denied), "request_error")
        self.assertEqual(control.classify(dict(denied, clean=False)), "incomplete")
        for row in (self.rows[0], denied):
            row["requests"][1][1] = "0" * 64
            self.assertEqual(control.classify(row), "unmatched_input")

    def test_missing_cases_and_changed_engine(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "records"
            for records in ([self.header, *self.rows[:-1]], [dict(self.header, engine={}), *self.rows],
                            [self.header, *self.rows, self.rows[0]]):
                path.write_text("".join(json.dumps(r) + "\n" for r in records))
                with self.assertRaises(ValueError):
                    control.check(path)


if __name__ == "__main__":
    unittest.main()
