"""Check the captured offline Lightpanda control against the revised pilot task."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch_pilot as pilot
import pilot_lp_source as control

FILE = pilot.RESULTS / "launch/pilot-control/selenium.jsonl"


def replay(*rows):
    path = Mock()
    path.read_bytes.return_value = b"\n".join(json.dumps(row).encode() for row in rows)
    return control.check(path)


class SeleniumControl(unittest.TestCase):
    def setUp(self):
        self.header, self.row = map(json.loads, FILE.read_bytes().splitlines())

    def test_pinned_source_and_target(self):
        candidate = pilot.candidates()[3]
        previous = pilot.r.read(pilot.RESULTS / "launch/pilot/v2/source.json")
        self.assertEqual(control.SOURCE, previous["source_sha256"])
        self.assertEqual(control.TASK, previous["task_sha256"])
        self.assertEqual(control.TASK, pilot.r.digest(candidate))
        self.assertEqual(control.TARGET, pilot.r.target_selector(candidate))
        self.assertIn(control.SELECT, control.READ)
        self.assertNotIn(candidate["after"], control.READ)
        result = control.check(FILE)
        self.assertEqual(result["expected"], dict(before=[""], after=[candidate["after"]]))
        self.assertEqual(result["observed"], result["expected"])
        self.assertTrue(result["matched"])
        self.assertEqual(result["public_corpus_credit"], 0)

    def test_keep_misses_and_reject_false_matches(self):
        for change, reason in (
            (dict(after=["only the first write"]), "miss"),
            (dict(before=self.row["after"]), "wrong_initial_state"),
            (dict(static_sha256="0" * 64), "unmatched_input"),
            (dict(requests=self.row["requests"] * 2), "unmatched_input"),
            (dict(page_error=True), "script_error"),
            (dict(window_ns=299_999_999), "unsettled"),
            (dict(network_quiet_ns=299_999_999), "unsettled"),
            (dict(clean=False), "incomplete")
        ):
            with self.subTest(reason=reason):
                row = dict(self.row, **change)
                with self.assertRaises(ValueError):
                    replay(self.header, row)
                report = replay(self.header, dict(row, outcome=reason))
                self.assertFalse(report["matched"])
                self.assertEqual(report["observed"]["after"], row["after"])
                self.assertEqual(report["public_corpus_credit"], 0)

    def test_require_one_attempt_in_the_pinned_environment(self):
        for rows in ((self.header,), (self.header, self.row, self.row),
                     (dict(self.header, interfaces=["lo", "eth0"]), self.row),
                     (dict(self.header, uid=0), self.row), (dict(self.header, engine={}), self.row)):
            with self.assertRaises(ValueError):
                replay(*rows)


if __name__ == "__main__":
    unittest.main()
