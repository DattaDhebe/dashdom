"""Exercise the public summary with the tracked reports and damaged local copies."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat_summary as compat


class ReportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def damage(self, source, change):
        original = compat.roster.read(compat.RESULTS / source)
        change(original)
        path = self.root / source
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(original), encoding="utf-8")

    def test_public_scopes_and_unavailable_pages(self):
        result = compat.summary()
        self.assertEqual(result["broader_website_compatibility"], "unverified")
        audit = result["static"]
        self.assertEqual((audit["selected"], audit["available"]), (100, 74))
        self.assertEqual((audit["original"]["shared"], audit["reviewed"]["shared"]), (63, 73))
        for policy, clean, partial in [("strict", 17, 0), ("recover", 16, 32), ("ac42533", 18, 33)]:
            row = result["scripted"][policy]
            self.assertEqual((row["selected"], row["clean"], row["partial"]), (100, clean, partial))
            self.assertEqual(row["clean_only_after_scripts"], 0)
        self.assertEqual(result["scripted"]["ac42533"]["controls"], 86)
        self.assertEqual(tuple(study[0] for study in compat.PUBLIC_RUNS.values()),
                         tuple(compat.check_read_dashboard.RUNS))
        for name, row in result["scripted"].items():
            key, policy, _ = compat.PUBLIC_RUNS[name]
            self.assertEqual(row["version"], compat.check_read_dashboard.RUNS[key].version)
            self.assertEqual(row["policy"], policy)
        for key, counts in {"988061b": (86, 16, 48), "256471c": (84, 18, 45),
                            "bbfa588": (82, 16, 43), "00e2b0d": (84, 17, 48),
                            "6b82827": (84, 18, 46), "5a448ef": (85, 17, 48),
                            "0cdcfcc": (84, 17, 48)}.items():
            row = result["scripted"][key]
            self.assertEqual((row["controls"], row["clean"], row["partial"]), counts)
            self.assertEqual((row["clean_only_after_scripts"], row["selected"]), (0, 100))
        self.assertEqual(result["local"]["definition"]["shared"], 4)
        self.assertEqual(result["local"]["interactions"]["shared"], 57)
        self.assertEqual(result["local"]["encoding"]["shared"], 17)
        cases = result["local"]["components"]
        self.assertEqual((cases["selected"], cases["passed"]["dashdom"], cases["shared"]), (8, 8, 7))
        self.assertEqual(list(cases["exceptions"]), ["component-html"])
        self.assertEqual(result["playwright"]["dashdom"]["exceptions"], ["read.all"])
        self.assertEqual(result["playwright"]["chromium"]["paired"], 117)

    def test_static_report_cannot_drop_an_unavailable_host(self):
        def drop(report):
            rows = report["cases"]
            rows.remove(next(row for row in rows if "unavailable" in row))
        self.damage("v1.0.0/first.json", drop)
        with self.assertRaises(ValueError):
            compat.static_reads(self.root)

    def test_partial_cannot_be_relabelled_even_with_recomputed_totals(self):
        def promote(report):
            rows = report["cases"]
            next(row for row in rows if row["result"] == "partial_match")["result"] = "matched"
            report["summary"] = compat.live_workflows.summarize(rows)
        self.damage("web-reads/recovery.json", promote)
        with self.assertRaises(ValueError):
            compat.script_reads(self.root, "recover")

    def test_local_inputs_and_counts_are_pinned(self):
        for name, change in [
            ("interactions", lambda r: r["cases"][0].update(sha256="0" * 64)),
            ("interactions", lambda r: r["groups"].clear()),
            ("interactions", lambda r: r.update(public_corpus_credit=1)),
            ("data", lambda r: r.update(suite_sha256="a" * 64)),
            ("history", lambda r: r["cases"].reverse()),
            ("locale", lambda r: r["cases"].pop()),
            ("indexed", lambda r: r["cases"][0]["engines"].pop("edge")),
            ("web-api", lambda r: r["versions"].update(chrome=None)),
            ("components", lambda r: r["summary"].update(verified_by_all_four=8)),
            ("encoding", lambda r: r.update(revision="f" * 40)),
            ("encoding", lambda r: r["cases"][1].update(name="changed")),
        ]:
            with self.subTest(suite=name):
                self.damage(compat.LOCAL[name][0], change)
                with self.assertRaises(ValueError):
                    compat.local_suite(self.root, name)

    def test_matrix_needs_both_clients(self):
        self.damage("playwright/dashdom.json", lambda r: r["results"]["node"].pop("read.all"))
        with self.assertRaises(ValueError):
            compat.paired(self.root)

    def test_markdown_links_and_cli_freshness(self):
        stdout = StringIO()
        with redirect_stdout(stdout):
            compat.main([])
        report = json.loads(stdout.getvalue())
        text = compat.markdown(report)
        self.assertIn("116/117", text)
        self.assertIn("[v2.0.1 recovery](results/web-reads/988061b.json)", text)
        self.assertIn("[Development bbfa588](results/web-reads/bbfa588.json)", text)
        self.assertIn("wider diagnostics", text)
        self.assertIn("Chrome and Edge differed", text)
        self.assertIn("90% website target remains unverified", text)
        links = re.findall(r"\]\(([^)]+)\)", text)
        self.assertEqual(len(links), len(compat.LOCAL) + len(compat.PUBLIC_RUNS) + 4)
        for link in links:
            self.assertTrue((compat.ROOT / "docs" / link).is_file(), link)
        page = self.root / "summary.md"
        page.write_text(text, encoding="utf-8")
        compat.main(["--markdown", "--check", str(page)])
        page.write_text(text.replace("116/117", "117/117"), encoding="utf-8")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failed:
            compat.main(["--markdown", "--check", str(page)])
        self.assertNotEqual(failed.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
