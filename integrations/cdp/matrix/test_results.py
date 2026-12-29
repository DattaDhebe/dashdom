"""Prevent a missing client or net improvement from hiding an individual loss."""
import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from results import load_report, regressions
from render import DATA, render


class Reports(unittest.TestCase):
    def setUp(self):
        self.base = load_report(DATA / "dashdom.json")

    def reject(self, report):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "report.json"
            path.write_text(json.dumps(report), encoding="utf8")
            with self.assertRaises(ValueError):
                load_report(path)

    def test_contract_and_totals(self):
        for key, value in (("paired", 40), ("passed_in_both", 0), ("sha256", "0" * 64),
                           ("engine", "chromium"), ("incomplete_clients", {"python": "TimeoutError"})):
            with self.subTest(field=key):
                self.reject({**self.base, key: value})

    def test_absent_observation(self):
        del self.base["results"]["node"]["navigation.goto"]
        self.reject(self.base)

    def test_wrong_outcome(self):
        self.base["results"]["python"]["navigation.goto"] = "skip"
        self.reject(self.base)

    def test_loss_in_one_binding(self):
        before = copy.deepcopy(self.base)
        after = copy.deepcopy(self.base)
        before["results"]["node"]["navigation.goto"] = "pass"
        after["results"]["node"]["navigation.goto"] = "fail"
        before["results"]["node"]["navigation.back"] = "fail"
        after["results"]["node"]["navigation.back"] = "pass"
        self.assertEqual(regressions(before, after), ["node/navigation.goto"])

    def test_reference_and_dashboard(self):
        ref = load_report(DATA / "chromium.json", "chromium")
        page = render()
        self.assertEqual(page.count("<tr id="), ref["defined"])
        self.assertNotIn("@@", page)


if __name__ == "__main__":
    unittest.main()
