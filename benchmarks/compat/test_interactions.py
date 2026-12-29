"""Offline tests for the local interaction suite and reporting boundaries."""

from collections import Counter
from contextlib import nullcontext
from html import escape
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import interactions
import workflows


class InteractionTests(unittest.TestCase):
    def test_independent_pages_and_answers(self):
        pages = list(interactions.cases())
        self.assertEqual(pages, list(interactions.cases()))
        self.assertEqual(len(pages), 57)
        groups = Counter(t["group"] for t, _ in pages)
        self.assertEqual(groups.pop("asynchronous"), 8)
        self.assertEqual(set(groups.values()), {7})
        self.assertEqual(len({t["id"] for t, _ in pages}), len(pages))
        self.assertEqual(len({page.split(b"<script>")[1] for _, page in pages}), len(pages))
        self.assertGreaterEqual(sum("field" in t for t, _ in pages), 20)
        for task, page in pages:
            with self.subTest(task=task["id"]):
                html = page.decode()
                self.assertEqual(task["path"], "/examples/" + task["id"] + ".html")
                self.assertRegex(task["id"], r"^[a-z-]+$")
                self.assertEqual(html.count('id="go"'), 1)
                self.assertIn(escape(task["button"]), html)
                self.assertIn(f'<output id="{task["target_id"]}">{escape(task["before"])}</output>', html)
                self.assertNotIn(task["after"], html)
                self.assertNotEqual(task["before"], task["after"])
                if "field" in task:
                    self.assertIn(task["field"]["name"], html)
                self.assertNotRegex(html, r"(https?:|\bsrc=|\bfetch\(|XMLHttpRequest)")

    def replay(self, browsers=(), unavailable=None, failure=None):
        adapters = {key: None if key == unavailable else SimpleNamespace(version="test")
                    for key in ("dashdom", *browsers)}

        def simulate(server, adapter, name, task, html):
            if adapter is None:
                return "launch_failed"
            return "wrong_initial_state" if (name, task["id"]) == failure else "pass"

        with patch.object(interactions, "engines", return_value=adapters), \
             patch.object(interactions, "replay", return_value=nullcontext(None)), \
             patch.object(interactions, "attempt", side_effect=simulate) as attempt:
            report = interactions.run(SimpleNamespace(dashdom=Path(__file__), progress=False))
        self.assertEqual(attempt.call_count, len(report["cases"]) * len(adapters))
        return report

    def test_even_full_local_agreement_earns_zero_website_credit(self):
        report = self.replay(interactions.REFERENCES)
        self.assertEqual(report["mode"], "local_examples")
        self.assertEqual(report["public_corpus_credit"], 0)
        self.assertEqual(report["broader_website_compatibility"], "not_measured")
        self.assertEqual(report["summary"]["verified_by_all_four"], 57)
        self.assertTrue(report["summary"]["all_passed"])
        self.assertEqual(sum(group["selected"] for group in report["groups"].values()), 57)

    def test_no_reference_and_partial_reference_are_distinguishable(self):
        single = self.replay()["summary"]
        self.assertEqual(single["results"], {"dashdom": {"pass": 57}})
        self.assertTrue(single["all_passed"])
        self.assertIsNone(single["verified_by_all"])
        self.assertIsNone(single["verified_by_all_four"])
        paired = self.replay(["edge"])["summary"]
        self.assertEqual(paired["verified_by_all"], 57)
        self.assertIsNone(paired["verified_by_all_four"])

    def test_unavailable_or_disagreeing_engines_cannot_reduce_denominator(self):
        missing = self.replay(interactions.REFERENCES, unavailable="chrome")["summary"]
        self.assertEqual(missing["selected"], 57)
        self.assertEqual(missing["results"]["chrome"], {"launch_failed": 57})
        self.assertFalse(missing["all_passed"])
        self.assertEqual(missing["verified_by_all_four"], 0)
        report = self.replay(interactions.REFERENCES, failure=("firefox", "event-extras"))
        self.assertEqual(report["groups"]["checkout"]["verified_by_all_four"], 6)
        self.assertEqual(report["summary"]["verified_by_all_four"], 56)
        self.assertFalse(report["summary"]["all_passed"])
        self.assertEqual(report["summary"]["results"]["firefox"], {"pass": 56, "wrong_initial_state": 1})

    def test_settled_text_rechecks_after_partial_text_and_node_replacement(self):
        tasks = [t for t, _ in interactions.cases() if "settle_ms" in t]
        self.assertEqual([t["id"] for t in tasks], ["delayed-pickup"])
        task = tasks[0]
        answer = [task["after"]]
        page, adapter = Mock(), Mock()
        adapter.texts.side_effect = [["Checking " + answer[0]], answer, answer, answer]
        page.evaluate.side_effect = [False, True]
        self.assertEqual(workflows.settled_text(adapter, page, Mock(), task), answer)
        self.assertEqual(page.evaluate.call_count, 2)
        with patch("workflows.time.monotonic", side_effect=[0, 5]):
            with self.assertRaises(workflows.Unavailable):
                workflows.settled_text(adapter, page, Mock(), task)

    def test_missing_results_and_duplicates_are_invalid(self):
        row = dict(id="only", engines={"dashdom": "pass"})
        with self.assertRaisesRegex(ValueError, "every engine"):
            interactions.summarize([row], {"dashdom": "x", "firefox": "x"})
        for rows in ([], [row, row]):
            with self.assertRaisesRegex(ValueError, "distinct"):
                interactions.summarize(rows, {"dashdom": "x"})

    def test_suite_identity_includes_actions_and_expectations(self):
        task, html = next(interactions.cases())
        fingerprints = set()
        for change in ({}, {"after": "different"}, {"button": "Other"}):
            with patch.object(interactions, "cases", return_value=[(dict(task, **change), html)]):
                fingerprints.add(self.replay()["suite_sha256"])
        self.assertEqual(len(fingerprints), 3)


if __name__ == "__main__":
    unittest.main()
