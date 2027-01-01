"""Offline checks for the public MCP accuracy rerun."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from xml.etree import ElementTree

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

    def test_published_runs_match_their_binaries_and_original_schedule(self):
        package = reads.RESULTS.parent / "v2.1.1" / "packages.json"
        release = json.loads(package.read_bytes())
        native = release["executables"]["win32-x64"]
        development = reads.RESULTS.parent / "document-256471c"
        candidate = json.loads((development / "paired.json").read_bytes())["run"]["builds"]["candidate"]
        startup = reads.RESULTS.parent / "page-startup"
        optimized = json.loads((startup / "overall.json").read_bytes())["run"]["builds"]["candidate"]
        jquery = reads.RESULTS.parent / "jquery"
        parser = json.loads((jquery / "candidate.json").read_bytes())["binary_sha256"]["dashdom"]
        callback = json.loads((jquery / "ready-after.json").read_bytes())["binary_sha256"]["dashdom"]
        scheduled = reads.RESULTS.parent / "scheduled-callbacks"
        timers = json.loads((scheduled / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        clients = reads.RESULTS.parent / "framework-clients"
        reader = json.loads((clients / "angular-after.json").read_bytes())["binary_sha256"]["dashdom"]
        blobs = reads.RESULTS.parent / "blob-reads"
        payload = json.loads((blobs / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        decoder = json.loads((blobs / "decoder.json").read_bytes())["binary_sha256"]["dashdom"]
        dates = reads.RESULTS.parent / "date-reads"
        instant = json.loads((dates / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        self.assertEqual(json.loads((dates / "matrix.json").read_bytes())["binary_sha256"]["dashdom"], instant)
        self.assertEqual(json.loads((dates / "playwright.json").read_bytes())["binary_sha256"], instant)
        self.assertEqual(json.loads((dates / "legacy.json").read_bytes())["executable_sha256"], instant)
        frames = reads.RESULTS.parent / "frame-reads"
        scratch = json.loads((frames / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        self.assertEqual(json.loads((frames / "playwright.json").read_bytes())["binary_sha256"], scratch)
        self.assertEqual(json.loads((frames / "legacy.json").read_bytes())["executable_sha256"], scratch)
        media = reads.RESULTS.parent / "media-fallback"
        fallback = json.loads((media / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        self.assertEqual(json.loads((media / "playwright.json").read_bytes())["binary_sha256"], fallback)
        self.assertEqual(json.loads((media / "legacy.json").read_bytes())["executable_sha256"], fallback)
        selections = reads.RESULTS.parent / "selection-reads"
        selected = json.loads((selections / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        self.assertEqual(json.loads((selections / "before.json").read_bytes())["binary_sha256"]["dashdom"], fallback)
        self.assertEqual(json.loads((selections / "edits.json").read_bytes())["binary_sha256"]["dashdom"], selected)
        self.assertEqual(json.loads((selections / "playwright.json").read_bytes())["binary_sha256"], selected)
        self.assertEqual(json.loads((selections / "legacy.json").read_bytes())["executable_sha256"], selected)
        deferred = selections / "on-demand"
        lazy = json.loads((deferred / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        self.assertEqual(json.loads((deferred / "edits.json").read_bytes())["binary_sha256"]["dashdom"], lazy)
        self.assertEqual(json.loads((deferred / "playwright.json").read_bytes())["binary_sha256"], lazy)
        self.assertEqual(json.loads((deferred / "legacy.json").read_bytes())["executable_sha256"], lazy)
        workers = reads.RESULTS.parent / "worker-blobs"
        built = json.loads((workers / "after.json").read_bytes())["binaries"]["dashdom"]
        self.assertEqual(json.loads((workers / "before.json").read_bytes())["binaries"]["dashdom"], lazy)
        self.assertEqual(json.loads((workers / "script-500.json").read_bytes())["executable_sha256"], built)
        self.assertEqual(json.loads((workers / "playwright.json").read_bytes())["binary_sha256"], built)
        self.assertEqual(json.loads((workers / "legacy.json").read_bytes())["executable_sha256"], built)
        channels = reads.RESULTS.parent / "message-channels"
        ports = json.loads((channels / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        self.assertEqual(json.loads((channels / "before.json").read_bytes())["binary_sha256"]["dashdom"], built)
        self.assertEqual(json.loads((channels / "playwright.json").read_bytes())["binary_sha256"], ports)
        for filename in ("legacy.json", "script-500.json"):
            self.assertEqual(json.loads((channels / filename).read_bytes())["executable_sha256"], ports)
        pools = reads.RESULTS.parent / "runtime-pools"
        indexes = json.loads((pools / "paired.json").read_bytes())["run"]["builds"]
        self.assertEqual(indexes["baseline"]["sha256"], ports)
        indexed = indexes["candidate"]["sha256"]
        for filename in ("legacy.json", "script-500.json"):
            self.assertEqual(json.loads((pools / filename).read_bytes())["executable_sha256"], indexed)
        service = reads.RESULTS.parent / "service-navigation"
        current = json.loads((service / "after.json").read_bytes())["binary_sha256"]["dashdom"]
        self.assertEqual(json.loads((service / "before.json").read_bytes())["binary_sha256"]["dashdom"], indexed)
        shadows = reads.RESULTS.parent / "declarative-shadow"
        parsed = json.loads((shadows / "after.json").read_bytes())["dashdom_sha256"]
        self.assertEqual(json.loads((shadows / "before.json").read_bytes())["dashdom_sha256"], current)
        for filename in ("legacy.json", "script-500.json"):
            self.assertEqual(json.loads((shadows / filename).read_bytes())["executable_sha256"], parsed)
        self.assertEqual(json.loads((shadows / "playwright.json").read_bytes())["binary_sha256"], parsed)
        events = reads.RESULTS.parent / "slot-events"
        slots = json.loads((events / "after.json").read_bytes())["dashdom_sha256"]
        self.assertEqual(json.loads((events / "before.json").read_bytes())["dashdom_sha256"], parsed)
        for filename in ("legacy.json", "first-500.json", "new-first.json", "new-second.json"):
            self.assertEqual(json.loads((events / filename).read_bytes())["executable_sha256"], slots)
        self.assertEqual(json.loads((events / "playwright.json").read_bytes())["binary_sha256"], slots)
        modules = reads.RESULTS.parent / "on-demand-apis"
        self.assertEqual(json.loads((modules / "indexed-before.json").read_bytes())["dashdom_sha256"], slots)
        demand = json.loads((modules / "indexed-after.json").read_bytes())["dashdom_sha256"]
        for path, bundle, digest in (
            (reads.RESULTS / "v2.1.1.json", None, native),
            (reads.RESULTS / "v2.1.1-updated.json", "2.1.1", native),
            (reads.RESULTS / "v2.1.1-2027-01-01.json", "2.1.1", native),
            (development / "mcp.json", "2.1.1", candidate["sha256"]),
            (startup / "mcp.json", "2.1.1", optimized["sha256"]),
            (jquery / "mcp.json", "2.1.1", parser),
            (jquery / "ready-mcp.json", "2.1.1", callback),
            (scheduled / "mcp.json", "2.1.1", timers),
            (clients / "mcp.json", "2.1.1", reader),
            (blobs / "mcp.json", "2.1.1", payload),
            (blobs / "decoder-mcp.json", "2.1.1", decoder),
            (dates / "mcp.json", "2.1.1", instant),
            (frames / "mcp.json", "2.1.1", scratch),
            (media / "mcp.json", "2.1.1", fallback),
            (selections / "mcp.json", "2.1.1", selected),
            (deferred / "mcp.json", "2.1.1", lazy),
            (workers / "mcp.json", "2.1.1", built),
            (channels / "mcp.json", "2.1.1", ports),
            (pools / "mcp.json", "2.1.1", indexed),
            (service / "mcp.json", "2.1.1", current),
            (shadows / "mcp.json", "2.1.1", parsed),
            (events / "mcp.json", "2.1.1", slots),
            (modules / "mcp.json", "2.1.1", demand),
        ):
            with self.subTest(path=path):
                report = json.loads(path.read_bytes())
                cases, schedule = reads.plan(bundle)
                self.assertEqual(report["expected_bundle"], cases["agent"]["expected_text"])
                self.assertEqual(report["definitions_sha256"], reads.source_digest("cases.json"))
                self.assertEqual(report["schedule_sha256"], reads.source_digest("observations.csv"))
                self.assertEqual(report["version"], release["version"])
                self.assertEqual(report["sha256"], digest)
                self.assertEqual(report["protocol"], "2025-06-18")
                self.assertIs(report["closed"], True)
                passed = Counter()
                for row, step in zip(report["observations"], schedule, strict=True):
                    key, mode, _ = step
                    self.assertEqual((row["case"], row["mode"], row["repetition"]), step)
                    self.assertEqual(row["result"], "pass", step)
                    self.assertIs(type(row["calls"]), int)
                    self.assertEqual(row["calls"], 1 if mode == "md" else 2)
                    self.assertIs(type(row["text_bytes"]), int)
                    self.assertGreater(row["text_bytes"], 0)
                    if mode == "css":
                        self.assertEqual(row["text_bytes"], len(cases[key]["expected_text"].encode()))
                    passed[mode] += 1
                self.assertEqual(passed, {"md": 32, "css": 32})

    def test_interrupted_public_runs_match_their_binaries_and_remain_unscored(self):
        for study in ("active-tabs", "mixed-tabs"):
            with self.subTest(study=study):
                folder = reads.RESULTS.parent / study
                digest = json.loads((folder / "active-new-first.json").read_bytes())["executable_sha256"]
                trial = json.loads((folder / "mcp-interrupted.json").read_bytes())
                self.assertEqual(trial["sha256"], digest)
                self.assertEqual(trial["definitions_sha256"], reads.source_digest("cases.json"))
                self.assertEqual(trial["schedule_sha256"], reads.source_digest("observations.csv"))
                self.assertEqual(trial["interrupted"], dict(case="iana", mode="md", repetition=1, reason="TimeoutError"))
                self.assertIs(trial["closed"], False)
                self.assertEqual([(r["case"], r["mode"], r["repetition"]) for r in trial["observations"]],
                                 self.schedule[:2])
                self.assertTrue(all(r["result"] == "pass" for r in trial["observations"]))

    def test_by_url_table_matches_the_three_runs_in_both_modes(self):
        root = reads.RESULTS
        with (root / "observations.csv").open(encoding="utf-8", newline="") as source:
            original = [row for row in csv.DictReader(source) if row["v210_result"] == "pass"]
        counts = [Counter((row["case"], row["mode"]) for row in original)]
        for path in (root / "v2.1.1-2027-01-01.json", root.parent / "blob-reads/mcp.json"):
            report = json.loads(path.read_bytes())
            self.assertTrue(report["start"].startswith("2027-01-01T"))
            counts.append(Counter((row["case"], row["mode"]) for row in report["observations"]
                                  if row["result"] == "pass"))

        page = (root / "index.html").read_text(encoding="utf-8")
        start = page.index('<table id="reads">')
        table = ElementTree.fromstring(page[start:page.index("</table>", start) + len("</table>")])
        self.assertEqual([cell.text for cell in table.findall("thead/tr/th")],
                         ["Page", "v2.1.0", "v2.1.1", "077ed44"])
        rows = table.findall("tbody/tr")
        self.assertCountEqual([row.attrib["data-case"] for row in rows], self.cases.keys())
        for row in [*rows, table.find("tfoot/tr")]:
            key = row.get("data-case")
            if key:
                link = row.find("th/a")
                self.assertEqual((link.get("href"), link.text),
                                 (self.cases[key]["url"], self.cases[key]["title"]))
            for cell, stats in zip(row.findall("td"), counts, strict=True):
                total = 0
                for mode in ("md", "css"):
                    passed = sum(stats[case, mode] for case in ([key] if key else self.cases))
                    self.assertEqual(cell.get("data-" + mode), str(passed))
                    total += passed
                planned = 8 if key else 64
                self.assertEqual(cell.text, f"{total}/{planned}")
                self.assertEqual(cell.get("class") == "miss", total < planned)

    def test_matchers_reject_partial_answers(self):
        case = self.cases["quotes"]
        self.assertFalse(reads.matches("md", case, "Albert Einstein"))
        self.assertTrue(reads.matches("md", case, "ALBERT Einstein / Jane **Austen**"))
        self.assertFalse(reads.matches("css", case, "Albert Einstein and Jane Austen"))
        self.assertTrue(reads.matches("css", case, "Albert\n Einstein  "))
        self.assertFalse(reads.matches("md", self.cases["routes"], "G24 · 08:15 → 08:45"))

    def test_cli_pins_manifest_before_navigation_and_can_replay_the_original(self):
        with TemporaryDirectory() as work:
            args = ["--dashdom", "dashdom", "--output", str(Path(work) / "report.json")]
            current = reads.parse_args(args)
            original = reads.parse_args(args + ["--bundle-version", "2.1.0"])
        cases, schedule = reads.plan(current.bundle_version)
        manifest = json.loads((reads.ROOT / "server.json").read_bytes())
        self.assertEqual(current.bundle_version, manifest["version"])
        self.assertIn(cases["agent"]["expected_text"], [p["identifier"] for p in manifest["packages"]])
        self.assertEqual(schedule, self.schedule)
        self.assertEqual(reads.plan(original.bundle_version), (self.cases, self.schedule))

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

    async def test_dead_worker_keeps_only_completed_steps_and_records_no_page_content(self):
        for error in (TimeoutError, EOFError, BrokenPipeError):
            worker = MockWorker([])
            worker.receive.side_effect = [dict(id=1, result={"structuredContent": {
                "markdown": "Example domain documentation examples"}}), error("private text")]
            worker.handshake = AsyncMock(return_value="2.1.1")
            worker.close = AsyncMock(return_value=False)
            with (self.subTest(error=error), patch.object(reads, "Worker", return_value=worker),
                  patch.object(reads.asyncio, "create_subprocess_exec", new_callable=AsyncMock)):
                report = await reads.measure(Path(__file__), "2.1.1")
                worker.close.assert_awaited_once()
                self.assertEqual(len(worker.calls), 2)
                self.assertEqual(len(report["observations"]), 1)
                self.assertEqual(report["observations"][0]["result"], "pass")
                self.assertEqual(report["interrupted"], dict(case="timetable", mode="md", repetition=1,
                                                            reason=error.__name__))
                self.assertNotIn("private text", json.dumps(report))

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
