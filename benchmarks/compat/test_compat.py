"""No real DNS, external requests or browsers are needed for these tests."""

import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect
import run
import score


class CorpusTests(unittest.TestCase):
    def test_wildcards_and_merged_groups(self):
        policy = (b"User-agent: *\nDisallow: /\nUser-agent: DashDOMCompatibility\n"
                  b"Disallow: /media/*/raw$\nDisallow: /~guest\nCrawl-delay: 2.5\n"
                  b"User-agent: dashdomcompatibility\nDisallow: /a*b*c\n"
                  b"Allow: /media/public/raw$\nRequest-rate: 2/4\n")
        for path in ["/media/internal/raw", "/%7Eguest", "/abxcdef"]:
            with self.assertRaisesRegex(collect.Unavailable, "robots_denied"):
                collect.robots_delay(policy, path)
        for path in ["/media/public/raw", "/media/test/raws", "/a", "/"]:
            self.assertEqual(collect.robots_delay(policy, path), 4)
        for pattern, path in [("/a*aa$", "/aa"), ("/~", "/"), ("/*a*b$", "/abx")]:
            self.assertFalse(collect.matches(pattern, path))
        self.assertEqual(collect.robots_delay(b"User-agent: *\nDisallow: /*.php$\n", "/"), 2)
        with self.assertRaises(collect.Unavailable):
            collect.robots_delay(b"User-agent: *\nCrawl-delay: NaN", "/")

    def test_inventory_has_distinct_hosts_and_real_checks(self):
        rows = collect.sites()
        self.assertEqual(len({r["id"] for r in rows}), 100)
        self.assertEqual(len({r["group"] for r in rows}), 10)
        self.assertGreaterEqual(len({r["language"] for r in rows}), 10)
        for row in rows:
            self.assertIn(row["selector"], {"title", "h1", "h2", "a[href]", "td"})
            self.assertGreater(len(row["contains"].strip()), 1)
            self.assertFalse(row.get("javascript"))

    def test_mixed_dns_answers_are_not_accepted(self):
        def answer(ip):
            return (0, 0, 0, "", (ip, 443))
        public = answer("1.1.1.1")
        with patch("collect.socket.getaddrinfo", return_value=[public]):
            self.assertEqual(collect.resolve("example.com"), "1.1.1.1")
        for ip in ("127.0.0.1", "10.1.2.3", "::1", "ff02::1", "::ffff:10.0.0.1"):
            with self.subTest(ip=ip), patch("collect.socket.getaddrinfo", return_value=[public, answer(ip)]):
                with self.assertRaisesRegex(collect.Unavailable, "non_public_address"):
                    collect.resolve("example.com")

    @patch("collect.resolve", return_value="1.1.1.1")
    @patch("collect.get")
    def test_blocked_robots_never_fetch_the_page(self, get, resolve):
        for response in [(403, None, None), (429, None, None), (302, None, None),
                         (200, "text/html", b"<p>Oops"),
                         (200, "text/plain", b"User-agent: *\nDisallow: /"),
                         (200, "text/plain", b"User-agent: *\nDisallow: /*$"),
                         (200, "text/plain", b"User-agent: *\nCrawl-delay: 90")]:
            get.reset_mock()
            get.return_value = response
            with self.subTest(response=response), self.assertRaises(collect.Unavailable):
                collect.collect(collect.sites()[0])
            self.assertEqual(get.call_count, 1)
            self.assertEqual(get.call_args.args[2], "/robots.txt")

    @patch("collect.time.sleep")
    @patch("collect.resolve", return_value="1.1.1.1")
    @patch("collect.get")
    def test_one_address_is_reused_and_redirects_are_not_followed(self, get, resolve, sleep):
        get.side_effect = [(200, "text/plain", b"User-agent: *\nCrawl-delay: 5"),
                           (301, None, None)]
        with self.assertRaisesRegex(collect.Unavailable, "document_http_301"):
            collect.collect(collect.sites()[0])
        self.assertEqual(resolve.call_count, 1)
        self.assertEqual([call.args[1] for call in get.call_args_list], ["1.1.1.1"] * 2)
        sleep.assert_called_once_with(5)

    def test_local_browser_endpoint_rejects_other_hosts_and_secrets(self):
        addr = "ws://127.0.0.1:9222"
        self.assertEqual(run.local_endpoint(addr), addr)
        for uri in ("http://example.com:9222", "https://127.0.0.1:9222",
                    "ws://127.0.0.1:9222/?token=value", "http://admin@127.0.0.1:9222"):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                run.local_endpoint(uri)


class ComparisonTests(unittest.TestCase):
    def test_saved_reports_reproduce_the_audit(self):
        audit = run.BASELINE.parents[1] / "site-audit"
        paired = json.loads((audit / "paired.json").read_text(encoding="utf-8"))
        result = score.score(paired)
        self.assertEqual(result["available"], 73)
        self.assertEqual(set(paired["versions"]), {"dashdom", "chrome", "edge", "firefox"})
        for label, passed in [("frozen", 62), ("reviewed", 72)]:
            self.assertEqual(result[label]["disagreements"], [])
            dashdom = result[label]["engines"]["dashdom"]
            self.assertEqual(dashdom, score.ratios(passed, 73, 100))
            self.assertFalse(dashdom["at_least_90_pct_of_selected"])
        missing = [r["id"] for r in paired["cases"] if "engines" in r and
                   r.get("reviewed_engines", r["engines"])["dashdom"]["result"] != "pass"]
        self.assertEqual(missing, ["www.nasa.gov"])

        # Compare the historical inputs with each other, even as new fixtures are added.
        documents = []
        for filename, failures in [("offline-before.json", ["invoice"]), ("offline.json", [])]:
            report = json.loads((audit / filename).read_text(encoding="utf-8"))
            documents.append({r["id"]: r["sha256"] for r in report["cases"]})
            self.assertEqual(len(documents[-1]), 15)
            self.assertEqual(report["summary"], run.summarize(report["cases"], report["versions"]))
            self.assertEqual([r["id"] for r in report["cases"] if
                              any(c["result"] != "pass" for c in r["engines"].values())], failures)
        self.assertEqual(*documents)

    def test_threshold_uses_exact_counts_and_all_sources(self):
        all_available_pass = score.ratios(73, 73, 100)
        self.assertTrue(all_available_pass["at_least_90_pct_of_available"])
        self.assertFalse(all_available_pass["at_least_90_pct_of_selected"])
        self.assertEqual(all_available_pass["among_selected_pct"], 73)
        self.assertIsNone(score.ratios(0, 0, 100)["among_available_pct"])
        self.assertTrue(score.ratios(90, 99, 100)["at_least_90_pct_of_selected"])

    @patch("run.time.sleep")
    @patch("run.collect")
    @patch("run.engines")
    def test_audit_cannot_hide_errors_or_drop_rows(self, engines, collect_page, _sleep):
        engines.return_value = {"dashdom": Mock(version="test"), "reference": None}
        engines.return_value["dashdom"].read.side_effect = lambda url, case: [case["contains"]]
        collect_page.return_value = ("text/html", b"<p>Example</p>")
        report = run.run(SimpleNamespace(live=True, limit=100, reviewed=True))
        self.assertEqual(collect_page.call_count, 73)
        result = score.score(report)
        self.assertEqual(result["available"], 73)
        self.assertEqual(result["reviewed"]["engines"]["reference"]["passed"], 0)
        self.assertEqual(len(result["frozen"]["disagreements"]), 73)
        with self.assertRaises(ValueError):
            score.score({**report, "cases": report["cases"][:-1]})
        with self.assertRaises(ValueError):
            score.score({**report, "reviewed_summary": {}})

    def test_local_scripts_have_separate_nonempty_expected_results(self):
        cases = [case for case, _ in run.fixtures()]
        self.assertEqual(len({case["id"] for case in cases}), 15)
        self.assertEqual(len(cases), 15)
        self.assertTrue(all(case["javascript"] and case["contains"]
                            for case in cases if case["group"] == "local_application"))

    def test_review_retains_frozen_manifest_coverage_and_exclusions(self):
        cases = collect.sites()
        skipped, updates = run.reviewed_plan(cases)
        baseline = json.loads(run.BASELINE.read_text(encoding="utf-8"))
        mismatches = {row["id"] for row in baseline["cases"] if "engines" in row
                      and all(item["result"] in {"content_mismatch", "no_match"}
                              for item in row["engines"].values())}
        self.assertEqual(len(skipped), 27)
        self.assertEqual(set(updates), mismatches)
        self.assertEqual(len(updates), 11)
        for revised in updates.values():
            self.assertEqual(set(revised), {"selector", "contains"})
        with self.assertRaisesRegex(ValueError, "different site manifest"):
            run.reviewed_plan(cases[::-1])

    @patch("run.time.sleep")
    @patch("run.collect")
    @patch("run.engines")
    def test_review_reads_once_and_preserves_both_scores(self, engines, collect_page, _sleep):
        inspect = Mock(version="test")
        inspect.read.side_effect = [[], ["Kotlin Documentation"], ["Packages"]]
        engines.return_value = {"dashdom": inspect}
        collect_page.return_value = ("text/html", b"<p>Only once</p>")
        rows = collect.sites()
        chosen = [next(r for r in rows if r["id"] == name)
                  for name in ("kotlinlang.org", "angular.dev", "archlinux.org")]
        plan = run.reviewed_plan(rows)
        with patch("run.sites", return_value=chosen), patch("run.reviewed_plan", return_value=plan):
            report = run.run(SimpleNamespace(live=True, limit=3, reviewed=True))
        self.assertEqual(collect_page.call_count, 2)
        self.assertEqual([call.args[0]["id"] for call in collect_page.call_args_list],
                         ["kotlinlang.org", "archlinux.org"])
        self.assertEqual(report["carried_forward"], 1)
        self.assertEqual(inspect.read.call_count, 3)
        before, after, _ = inspect.read.call_args_list
        self.assertEqual(before.args[0], after.args[0])
        self.assertEqual(before.args[1]["selector"], "h1")
        self.assertEqual(after.args[1]["selector"], "title")
        self.assertEqual(report["summary"]["dashdom"]["results"], {"pass": 1, "no_match": 1})
        self.assertEqual(report["reviewed_summary"]["dashdom"]["results"], {"pass": 2})
        self.assertEqual(report["reviewed_summary"]["dashdom"]["source_unavailable"], 1)
        self.assertNotIn("Only once", json.dumps(report))

    def test_failures_count_and_page_text_is_never_logged(self):
        adapter = Mock()
        case = {"contains": "Hi there"}
        for values, result in (([], "no_match"), (["private"], "content_mismatch"),
                               (["HI\n there"], "pass")):
            adapter.read.return_value = values
            measured = run.measure(adapter, "unused", case)
            self.assertEqual(measured["result"], result)
            self.assertNotIn("private", json.dumps(measured))
        adapter.read.side_effect = RuntimeError("private")
        self.assertEqual(run.measure(adapter, "unused", case)["result"], "adapter_error")
        self.assertEqual(run.measure(None, "unused", case)["result"], "launch_failed")

    @patch("run.collect")
    @patch("run.engines")
    def test_public_documents_are_replayed_locally_with_no_script_flag(self, engines, fetch):
        skim = Mock(version="test")
        skim.read.return_value = ["Downloads"]
        engines.return_value = {"dashdom": skim, "chrome": None}
        fetch.return_value = "text/html", b"<script>private</script>"
        report = run.run(SimpleNamespace(live=True, limit=1))
        self.assertEqual(fetch.call_count, 1)
        self.assertNotIn("private", json.dumps(report))
        self.assertEqual(report["summary"]["dashdom"]["results"], {"pass": 1})
        self.assertEqual(report["summary"]["chrome"]["results"], {"launch_failed": 1})
        url, case = skim.read.call_args.args
        self.assertTrue(url.startswith("http://127.0.0.1:"))
        with patch("run.subprocess.run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps({"url": url, "elements": []}))) as launch:
            run.DashDOM.read(Mock(executable="dashdom"), url, case)
            self.assertIn("--no-js", launch.call_args.args[0])
            self.assertNotIn(case["url"], launch.call_args.args[0])

    def test_unavailable_sources_do_not_become_browser_passes(self):
        rows = [{"unavailable": "robots_denied"},
                {"engines": {"dashdom": {"result": "no_match", "elapsed_ms": 1}}}]
        stat = run.summarize(rows, ["dashdom"])["dashdom"]
        self.assertEqual(stat["selected"], 2)
        self.assertEqual(stat["source_unavailable"], 1)
        self.assertEqual(stat["results"], {"no_match": 1})
        self.assertIsNone(stat["pass_median_ms"])


if __name__ == "__main__":
    unittest.main()
