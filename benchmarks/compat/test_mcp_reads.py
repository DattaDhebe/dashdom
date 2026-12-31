"""Offline checks for the public MCP accuracy rerun."""
from collections import Counter
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_reads as reads


class Checks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cases, self.schedule = reads.plan()

    def test_original_schedule_and_answers(self):
        self.assertEqual(reads.source_digest("cases.json"),
                         "bf76c19e9b0034c5a39c4b915b232ee9457fb7727c6b0ec1a7cf7b13d686c852")
        self.assertEqual(reads.source_digest("observations.csv"),
                         "ae8a8b9c2eb3cafeffd858aac0709d6c918f0d5ffa8c38893fb73184cc9cd375")
        counts = Counter((key, mode) for key, mode, _ in self.schedule)
        self.assertEqual(len(counts), 16)
        self.assertEqual(set(counts.values()), {4})

    def test_matchers_reject_partial_answers(self):
        case = self.cases["quotes"]
        self.assertFalse(reads.matches("md", case, "Albert Einstein"))
        self.assertTrue(reads.matches("md", case, "ALBERT Einstein / Jane **Austen**"))
        self.assertFalse(reads.matches("css", case, "Albert Einstein and Jane Austen"))
        self.assertTrue(reads.matches("css", case, "Albert\n Einstein  "))
        self.assertFalse(reads.matches("md", self.cases["routes"], "G24 · 08:15 → 08:45"))

    def test_new_bundle_is_a_distinct_exact_expectation(self):
        cases, schedule = reads.plan("2.1.1")
        self.assertEqual(self.schedule, schedule)
        self.assertEqual([k for k in cases if cases[k] != self.cases[k]], ["agent"])
        before = self.cases["agent"]
        after = cases["agent"]
        self.assertEqual(before["url"], after["url"])
        self.assertEqual(before["selector"], after["selector"])
        for mode in ("md", "css"):
            self.assertTrue(reads.matches(mode, after, after["expected_text"]))
            self.assertFalse(reads.matches(mode, after, before["expected_text"]))
            self.assertFalse(reads.matches(mode, before, after["expected_text"]))
        with self.assertRaises(ValueError):
            reads.plan("latest")

    async def test_failed_navigation_counts_once_without_extraction_or_retry(self):
        worker = MockWorker([{"isError": True, "content": "page content"}])
        row = await reads.observe(worker, self.cases["quotes"], "css")
        self.assertEqual(row, dict(result="navigation_error", calls=1, text_bytes=None))
        self.assertEqual(len(worker.calls), 1)

    async def test_selector_checks_the_first_text_and_discards_page_data(self):
        worker = MockWorker([{"structuredContent": {}},
                             {"structuredContent": {"texts": ["Wrong", "Albert Einstein"]}}])
        row = await reads.observe(worker, self.cases["quotes"], "css")
        self.assertEqual(row, dict(result="mismatch", calls=2, text_bytes=5))
        self.assertEqual(worker.calls[0]["arguments"]["view"], "summary")
        self.assertEqual(worker.calls[1], dict(name="dashdom_extract", arguments=dict(
            selector=".quote .author", text_only=True, limit=1)))

    async def test_markdown_requires_one_scripted_navigation(self):
        case = self.cases["routes"]
        worker = MockWorker([{"structuredContent": {"markdown": case["expected_text"]}}])
        row = await reads.observe(worker, case, "md")
        self.assertEqual(row["result"], "pass")
        self.assertEqual(worker.calls, [dict(name="dashdom_navigate", arguments=dict(
            url=case["url"], view="markdown", javascript=True, timeout_ms=10000))])


class MockWorker:
    def __init__(self, results):
        self.calls = []
        self.receive = AsyncMock(side_effect=[dict(id=i, result=r) for i, r in enumerate(results, 1)])

    def send(self, method, arguments):
        self.calls.append(arguments)
        return len(self.calls)


if __name__ == "__main__":
    unittest.main()
