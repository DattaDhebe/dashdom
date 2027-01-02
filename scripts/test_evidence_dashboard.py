"""Exercise offline generation. Add --chrome PATH to verify all three pages in Chromium."""

import argparse
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence_dashboard as dashboard


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = dashboard.collect()

    def test_rebuild_without_network(self):
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")):
            outputs = dashboard.generate(self.rows)
        self.assertEqual(len(outputs), 4)
        for path, content in outputs.items():
            self.assertEqual(path.read_text(encoding="utf-8"), content, path.name)
        for row in self.rows:
            self.assertTrue((dashboard.DOCS / row["raw"]).is_file())
            self.assertTrue(row["reproduce"].startswith(dashboard.GITHUB))
            self.assertEqual(row["total"], sum(row[key] for key in dashboard.COUNTS))

    def test_dates_follow_their_source(self):
        self.assertEqual(dashboard.start_day("2027-01-01T23:59:00Z"), "2027-01-01")
        for stamp in ("2027-01-02", "2027-01-02T04:00:00", "2027-01-02T04:00:00+05:30"):
            with self.assertRaisesRegex(ValueError, "UTC run start"):
                dashboard.start_day(stamp)
        local = [r for r in self.rows if r["date_basis"] == "study_ist"]
        self.assertEqual(len(local), 18)
        for row in local:
            self.assertIn(row["raw"].split("/")[2], ("callbacks", "window-ids", "background-reads"))
            self.assertIn("2027-01-02 · Study date (UTC+05:30)", dashboard.render_row(row))
        for row in self.rows:
            if row["study"] in ("compatibility", "protocol", "worker"):
                self.assertEqual(row["date_basis"], "start_utc")
            elif row["study"] == "pilot":
                self.assertEqual(row["date_basis"], "plan")
            elif row["study"] == "paired":
                self.assertEqual(row["date_basis"], "study")
        archives = [r["raw"] for r in self.rows if r["date_basis"] == "archive_utc"]
        self.assertCountEqual(archives, ["results/release-windows/v2.1.1/playwright.json",
                                         "results/mixed-tabs/playwright.json", "results/playwright/chromium.json"])
        for page in dashboard.PAGES:
            rendered = dashboard.panel(page, self.rows)
            self.assertNotIn("dates in UTC", rendered)
            self.assertIn("Date source", rendered)

    def test_worker_diagnostics_are_separate_from_public_answers(self):
        rows = [r for r in self.rows if r["study"] == "worker"]
        self.assertEqual([r["correct"] for r in rows], [3, 4, 4, 4, 4, 4, 4, 4, 4])
        self.assertTrue(all(r["total"] == 4 and r["change"] is None and not r["public_corpus_credit"]
                            and r["timing_withheld"] for r in rows))
        self.assertIn("failed (expected script error)", dashboard.timing(rows[0]))
        self.assertNotIn("reads/s", dashboard.timing(rows[-1]))
        self.assertNotIn("Offline decision checks", dashboard.panel("compatibility", self.rows))
        self.assertNotIn("Paced offline checks", dashboard.panel("compatibility", self.rows))
        paced = [r for r in rows if r["workload"] == "Paced offline checks"]
        self.assertEqual(len(paced), 3)
        self.assertEqual(len({row["decisions"][0]["input_sha256"] for row in paced}), 1)
        for row in paced:
            self.assertIn("Waits · document", dashboard.timing(row))
            self.assertIn("partial · script error", dashboard.timing(row))
            self.assertEqual([case["actual"] for case in row["decisions"]], ["pass", "control", "denied", "partial"])

    def test_comparable_only(self):
        public = [r for r in self.rows if r["workload"] == "100 public sites"]
        self.assertEqual([(r["correct"], r["partial"]) for r in public[:2]], [(17, 0), (16, 32)])
        self.assertTrue(all(r["total"] == 100 for r in public))
        self.assertIsNone(public[1]["change"])  # New script policy.
        self.assertIsNone(public[3]["change"])  # Wider diagnostics.
        self.assertEqual(public[2]["change"]["correct"], 2)
        for study in ("platform", "workload", "series", "engine"):
            a, b = (dict(public[-1]) for _ in range(2))
            b[study] += " changed"
            self.assertIsNone(dashboard.comparisons([a, b])[1]["change"])

    def test_release_scope_and_development_checks(self):
        roots = [r for r in self.rows if r["workload"] == "Open shadow roots"]
        release, = [r for r in roots if r["channel"] == "release"]
        self.assertEqual((release["correct"], release["failed"], release["untested"]), (4, 16, 0))
        changed, = [r for r in roots if r["change"] and r["change"]["correct"]]
        self.assertEqual((changed["correct"], changed["change"]["correct"]), (20, 16))
        self.assertEqual(len(roots), 10)
        for _, version, _, digest, _ in dashboard.RECHECKS:
            item, = [row for row in roots if row["version"] == version + " · ZIP"]
            self.assertEqual((item["correct"], item["binary_sha256"]), (20, digest))
            candidates = [r for r in self.rows if r["study"] == "history" and r["version"] == version]
            self.assertEqual([r["binary_sha256"] for r in candidates], [digest, digest])
        compact = [r for r in self.rows if r["study"] == "history"]
        self.assertEqual([r["correct"] for r in compact], [800] * 16)
        self.assertTrue(all(r["change"] is None for r in compact))

    def test_wrong_worker(self):
        with patch.object(dashboard, "DEV", "0" * 64), self.assertRaisesRegex(ValueError, "executable"):
            list(dashboard.playwright_rows())

    def test_mcp_duplicate_and_missing_attempts(self):
        from check_contributing import mcp_reads

        source = mcp_reads.RESULTS
        lines = (source / "observations.csv").read_text(encoding="utf-8").splitlines(keepends=True)
        release = json.loads((source / "v2.1.1.json").read_bytes())
        with TemporaryDirectory() as temp, patch.object(mcp_reads, "RESULTS", Path(temp)):
            root = Path(temp)
            (root / "cases.json").write_bytes((source / "cases.json").read_bytes())
            for changed in (lines[:-1], [*lines[:-1], lines[1]]):
                (root / "observations.csv").write_text("".join(changed), encoding="utf-8", newline="\n")
                with self.assertRaisesRegex(ValueError, "incomplete MCP"):
                    list(dashboard.mcp_rows())
            (root / "observations.csv").write_bytes((source / "observations.csv").read_bytes())
            observations = release["observations"]
            for changed in (observations[:-1], [*observations[:-1], observations[0]]):
                (root / "v2.1.1.json").write_text(json.dumps(dict(release, observations=changed)), encoding="utf-8")
                with self.assertRaises(ValueError):
                    list(dashboard.mcp_rows())

    def test_paired_time_and_bytes(self):
        rows = [r for r in self.rows if r["study"] == "paired"]
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertEqual((row["correct"], row["failed"], row["total"]), (800, 0, 800))
            self.assertLessEqual(row["ci95"][1], .80)
            self.assertIn("95% interval", dashboard.timing(row))
            self.assertEqual(row["measurements"]["mcp_calls"], 1800 if row["engine"] == "DashDOM" else 800)
            self.assertIsNone(row["change"])
        self.assertNotIn("no recorded run", dashboard.INTRO["playwright"])

    def test_local_protocol_timings_are_verified(self):
        archived = dashboard.read("launch/protocol-three/report.json")
        recorded = [r for r in self.rows if r["workload"] == "Local scripted reads"]
        self.assertEqual(len(recorded), len(archived["results"]))
        for row in recorded:
            values = archived["results"][row["engine"].lower()]
            self.assertEqual(row["measurements"], values)
            if "cold" in values:
                self.assertEqual(values["cold"]["n"] + values["warm"]["n"], row["total"])
                self.assertIn("ms p95", dashboard.timing(row))
        archived["results"]["dashdom"]["total"] += 1
        with patch.object(dashboard, "read", return_value=archived), self.assertRaisesRegex(ValueError, "protocol"):
            list(dashboard.protocol_rows())

    def test_protocol_rejects_ambiguous_status_and_boolean_counters(self):
        source = dashboard.DATA / "launch/protocol-three"
        with TemporaryDirectory() as temp, patch.object(dashboard, "DATA", Path(temp)):
            folder = Path(temp) / "launch/protocol-three"
            shutil.copytree(source, folder)
            file = folder / "raw.jsonl"
            raw = file.read_bytes()
            file.write_bytes(raw.replace(b'"status":"correct"', b'"status":"failed","status":"correct"', 1))
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                list(dashboard.protocol_rows())
            file.write_bytes(raw)
            report = dashboard.read("launch/protocol-three/report.json")
            report["schedule"]["concurrency"] = True
            (folder / "report.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "protocol"):
                list(dashboard.protocol_rows())

    def stage_pilot(self, *, failed=False):
        from compat import launch_pilot as pilot, test_launch_pilot as fixtures

        original = dashboard.DATA / "launch/pilot/v2"
        temp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(dashboard, "DATA", temp))
        base = temp / "launch/pilot"
        shutil.copytree(original, base / "v2")
        marker, samples = fixtures.trial()
        if failed:
            samples[1]["observation"] = {"result": "denied"}
            samples[1]["metrics"] = None
            samples[-1]["observation"] = {"result": "timeout"}
            samples[3]["inputs"]["responses"][0] = pilot.r.digest("different")
            samples[3]["inputs"]["static_sha256"] = samples[3]["inputs"]["responses"][0]
        folder = base / "runs" / pilot.r.digest(marker)
        folder.mkdir(parents=True)
        pilot.write(folder / "registration.json", marker)
        pilot.write(folder / "host.json", fixtures.fixture_host())
        (folder / "raw.jsonl").write_bytes(b"".join((json.dumps(row) + "\n").encode() for row in samples))
        pilot.write(folder / "report.json", pilot.derive(folder))
        entry, _ = dashboard.pilot_entry(folder)
        pilot.write(base / "runs.json", [entry])
        return folder, entry

    def test_registered_downloads_and_all_cold_counters(self):
        folder, entry = self.stage_pilot()
        rows = dashboard.comparisons(list(dashboard.pilot_rows()))
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(row["date_basis"], "start_utc")
            self.assertEqual(row["measurements"]["n"], 10)
            self.assertEqual(row["raw_sha256"], entry["raw_sha256"])
            self.assertEqual(dashboard.DATA / row["raw"].removeprefix("results/"), folder / "raw.jsonl")
            html = dashboard.render_row(row)
            self.assertIn(row["raw"], html)
            for phrase in ("Cold median", "p95", "reads/s", "reply bytes", "peak tree RSS",
                           "CDP only" if row["engine"] == "Chromium" else "20 MCP calls"):
                self.assertIn(phrase, html)
        panel = dashboard.panel("compatibility", rows)
        self.assertNotIn("awaiting review", panel)
        self.assertNotIn("unit test", panel)

    def test_registered_pilot_suppresses_unmatched_timings(self):
        self.stage_pilot(failed=True)
        rows = dashboard.comparisons(list(dashboard.pilot_rows()))
        self.assertTrue(all("measurements" not in row and "timing withheld" in row["note"] for row in rows))
        self.assertEqual((rows[0]["unavailable"], rows[-1]["failed"]), (1, 1))
        self.assertIn("Case 2 · denied", dashboard.timing(rows[0]))
        self.assertIn("No misses", dashboard.timing(rows[1]))
        self.assertIn("Case 10 · timeout", dashboard.timing(rows[2]))
        for row in rows:
            self.assertEqual(len(row["timing_withheld"]), 3)
            self.assertNotIn("reads/s", dashboard.render_row(row))
            self.assertIn("response bytes or request policies differed", dashboard.timing(row))

    def test_index_rejects_overwritten_runs_and_private_files(self):
        folder, entry = self.stage_pilot()
        index = folder.parents[1] / "runs.json"
        with self.assertRaisesRegex(ValueError, "registered"):
            dashboard.pilot_entry(index.parent / "v2")
        index.write_text(json.dumps([entry, entry]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            list(dashboard.pilot_rows())
        index.write_text(json.dumps([entry]))
        note = folder / "private-notes"
        note.write_text("secret")
        with self.assertRaisesRegex(ValueError, "four reviewed"):
            list(dashboard.pilot_rows())
        note.unlink()
        file = folder / "raw.jsonl"
        file.write_bytes(b" " + file.read_bytes())
        with self.assertRaisesRegex(ValueError, "differs from its index"):
            list(dashboard.pilot_rows())

    def test_missing_or_inconsistent_pilot(self):
        records = [r for r in self.rows if r["study"] == "pilot"]
        self.assertEqual(len(records), 3)
        for row in records:
            self.assertEqual((row["status"], row["total"], row["untested"], row["public_corpus_credit"]),
                             ("planned", 10, 10, 0))
            self.assertIn("no attempts", row["note"])
            self.assertIsNone(row["change"])
        archived = dashboard.DATA / "launch/pilot/v2"
        with TemporaryDirectory() as temp, patch.object(dashboard, "DATA", Path(temp)):
            folder = Path(temp) / "launch/pilot/v2"
            folder.mkdir(parents=True)
            with self.assertRaises(FileNotFoundError):
                list(dashboard.pilot_rows())
            raw = (archived / "raw.jsonl").read_bytes()
            (folder / "raw.jsonl").write_bytes(raw)
            report = json.loads((archived / "report.json").read_bytes())
            report["rows"][0].update(correct=1, untested=9)
            (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "differs"):
                list(dashboard.pilot_rows())
            (folder / "raw.jsonl").write_bytes(raw.replace(b"untested", b"pass", 1))
            with self.assertRaises(ValueError):
                list(dashboard.pilot_rows())


def check_ui(executable):
    from check_home import serve
    from playwright.sync_api import sync_playwright

    root = dashboard.DOCS
    paths = {"/" + name + ".html": root / (name + ".html") for name in dashboard.PAGES}
    for path in [root / "results/history.json", dashboard.OUTPUT, *(root / "results/web-reads").glob("*.json")]:
        paths["/" + path.relative_to(root).as_posix()] = path
    errors = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            file = paths.get(self.path)
            if not file:
                return self.send_error(404)
            data = file.read_bytes()
            self.send_response(200)
            kind = "application/json" if file.suffix == ".json" else "text/html"
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with serve(Handler) as (_, origin), sync_playwright() as api:
        base = origin + "/"
        browser = api.chromium.launch(executable_path=str(executable.resolve()))
        page = browser.new_page(service_workers="block", reduced_motion="reduce")
        page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_default_timeout(5000)
        for name in dashboard.PAGES:
            page.goto(base + name + ".html#evidence")
            panel = page.locator("#evidence")
            table = panel.get_by_role("table")
            visible = table.locator("tbody tr:visible")
            total = visible.count()
            assert table.get_by_role("columnheader").count() == 10
            assert table.get_by_role("rowheader").count() == total > 0
            for width in (1280, 768, 320):
                page.set_viewport_size({"width": width, "height": 850})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if width <= 768:
                    assert panel.locator(".window").evaluate("el => el.scrollWidth <= el.clientWidth")
                panel.locator("select[name=channel]").select_option("release")
                assert 0 < visible.count() < total
                assert visible.evaluate_all("rows => rows.every(r => r.dataset.channel === 'release')")
                panel.locator("#evidence-reset").press("Enter")
                assert visible.count() == total
                by_date = panel.get_by_label("Date source")
                basis = "plan" if name == "compatibility" else "study_ist"
                by_date.select_option(basis)
                assert 0 < visible.count() < total
                assert all(dashboard.DATE_BASES[basis] in label for label in visible.locator("th").all_text_contents())
                if width <= 768:
                    assert panel.locator(".window").evaluate("el => el.scrollWidth <= el.clientWidth")
                panel.locator("#evidence-reset").press("Enter")
                assert by_date.input_value() == "" and visible.count() == total
            with page.expect_download() as save:
                panel.locator('a[download]').first.click()
            assert save.value.path().read_bytes() == dashboard.OUTPUT.read_bytes()
            if name == "playwright":
                panel.locator("select[name=workload]").select_option("Open shadow roots")
                assert visible.count() == 10
                assert visible.filter(has_text="a24e164 · ZIP").count() == 1
                page.locator("#state").select_option("gap")
                assert page.locator("#operations tr:visible").count() == 1
                assert visible.count() == 10
            elif name == "compatibility":
                page.locator("#sites tr").first.wait_for()
                assert page.locator("#sites tr").count() == 100
            else:
                panel.locator("select[name=workload]").select_option("Local scripted reads")
                visible.first.locator("summary").press("Enter")
                assert "ms p95" in visible.first.locator("details[open]").inner_text()
                panel.locator("select[name=workload]").select_option("Offline decision checks")
                assert visible.count() == 6
                visible.first.locator("summary").press("Enter")
                assert "failed (expected script error)" in visible.first.locator("details[open]").inner_text()
                panel.locator("select[name=workload]").select_option("Paced offline checks")
                assert visible.count() == 3
                visible.first.locator("summary").press("Enter")
                assert "Waits · document" in visible.first.locator("details[open]").inner_text()
                assert panel.locator(".window").evaluate("el => el.scrollWidth <= el.clientWidth")
                panel.locator("select[name=workload]").select_option("Local paired time · trial 1")
                assert visible.count() == 2
                visible.first.locator("summary").press("Enter")
                assert "95% interval" in visible.first.locator("details[open]").inner_text()
                panel.locator("select[name=workload]").select_option("Local replies · trial 1")
                assert visible.count() == 8
                assert visible.filter(has_text="Paired with 6f7a1ef").count() == 1
                assert visible.filter(has_text="Paired with a24e164").count() == 1
                panel.locator("select[name=platform]").select_option("Linux x64")
                assert visible.count() == 0 and "No matching" in panel.locator("#evidence-count").inner_text()
                page.locator("#releases").press("Enter")
                assert page.locator("#plot .row").count() > 0
        assert not errors, errors
        print(f"Chrome {browser.version} verified filters, downloads, native controls and narrow screens")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--chrome", type=Path)
    args, remaining = parser.parse_known_args()
    result = unittest.main(argv=[sys.argv[0], *remaining], exit=False)
    if not result.result.wasSuccessful():
        sys.exit(1)
    if args.chrome:
        check_ui(args.chrome)
