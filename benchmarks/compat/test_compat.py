"""No real DNS, external requests or browsers are needed for these tests."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect
import js_snapshots
import project_pages
import run
import score
import workflows


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.plan = Path(folder.name) / "plan.json"
        self.manifest = collect.sites()
        self.html = b"<output id=answer>initial</output>"
        self.task = dict(url=self.manifest[0]["url"], sha256=js_snapshots.digest(self.html),
                         target_id="answer", before="initial", after="hidden result",
                         field=dict(name="hidden label", value="private value"), button="Go")

    def write(self, *tasks):
        self.plan.write_bytes(json.dumps(dict(format=workflows.FORMAT, tasks=tasks)).encode())

    def test_registration_binds_sources_and_expected_transitions_before_launch(self):
        self.write(self.task)
        args = SimpleNamespace(trusted_plan=self.plan, first=None, register=True)
        with patch("workflows.engines") as engines:
            receipt = workflows.run(args)
            args.register, args.registration = False, receipt["registration"]
            self.write(dict(self.task, button="Other"))
            with self.assertRaisesRegex(ValueError, "Register the plan"):
                workflows.run(args)
            engines.assert_not_called()
        self.assertEqual((receipt["planned"], receipt["selected"]), (1, 100))
        self.assertNotIn("private", json.dumps(receipt))

    def test_reject_unregistered_actions_wrong_urls_and_duplicate_copies(self):
        for changes in (dict(url="https://www.python.org/other"), dict(after="initial"),
                        dict(target_id="answer, script"), dict(field=dict(name="q", value="")),
                        dict(script="arbitrary script"), dict(button=None)):
            self.write(dict(self.task, **changes))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                workflows.register(self.plan, self.manifest)
        for changes in (dict(url=self.manifest[1]["url"]), dict(sha256="f" * 64)):
            self.write(self.task, dict(self.task, **changes))
            with self.assertRaisesRegex(ValueError, "distinct"):
                workflows.register(self.plan, self.manifest)

    def test_optional_first_attempt_binding_uses_validated_hashes(self):
        first = workflows.ROOT / "docs/results/v0.9.0/first.json"
        archived = json.loads(first.read_bytes())
        self.write(self.task)
        with self.assertRaisesRegex(ValueError, "digest differs"):
            workflows.register(self.plan, self.manifest, first)
        self.write(dict(self.task, sha256=archived["cases"][0]["sha256"]))
        receipt, _ = workflows.register(self.plan, self.manifest, first)
        standalone, _ = workflows.register(self.plan, self.manifest)
        self.assertNotEqual(receipt["registration"], standalone["registration"])

    def test_missing_and_changed_copies_never_run_or_reduce_denominator(self):
        self.write(self.task, dict(self.task, url=self.manifest[1]["url"], sha256="f" * 64))
        binding, _ = workflows.register(self.plan, self.manifest)
        (self.plan.parent / "www.python.org.html").write_bytes(b"changed")
        args = SimpleNamespace(trusted_plan=self.plan, first=None, register=False, dashdom=self.plan,
                               registration=binding["registration"])
        with patch("workflows.engines", return_value={"dashdom": Mock(version="a")}), \
                patch("workflows.replay"), patch("workflows.attempt") as attempt:
            report = workflows.run(args)
            attempt.assert_not_called()
        summary = report["summary"]
        self.assertEqual(summary["unavailable"],
                         dict(not_planned=98, digest_mismatch=1, missing_or_invalid_file=1))
        self.assertEqual((summary["selected"], summary["verified_site_copies"]), (100, 0))
        self.assertNotIn("hidden", json.dumps(report))
        self.assertNotIn("private", json.dumps(report))

    def test_require_unique_initial_and_final_state_and_one_request_each(self):
        task = dict(self.task, path="/", language="en")
        workflows.check_before(dict(task, before=None), [])
        for values in ([], ["wrong"], ["initial", "initial"]):
            with self.assertRaisesRegex(collect.Unavailable, "wrong_initial_state"):
                workflows.check_before(task, values)

        def attempt(control, final, requests=1):
            server = SimpleNamespace(server_port=1234, requests=0)

            def visit(texts, count):
                server.requests += count
                return texts

            adapter = Mock()
            adapter.read.side_effect = lambda *_: visit(control, 1)
            with patch("workflows.dashdom_action", side_effect=lambda *_: visit(final, requests)):
                return workflows.attempt(server, adapter, "dashdom", task, self.html)

        answer = [task["after"]]
        self.assertEqual(attempt(answer, answer), "already_static")
        self.assertEqual(attempt([], answer * 2), "wrong_final_state")
        self.assertEqual(attempt([], answer, 2), "action_request_count")
        self.assertEqual(attempt([], answer), "pass")

    def test_threshold_requires_paired_agreement_and_full_manifest(self):
        versions = {"dashdom": "a", "firefox": "b"}
        rows = [{"id": x["id"], "engines": dict.fromkeys(versions, "pass")} for x in self.manifest]
        for index in range(89, 100):
            rows[index] = dict(id=rows[index]["id"], unavailable="not_planned")
        self.assertFalse(workflows.summarize(rows, versions, False)["at_least_90_verified_copies"])
        rows[89] = dict(id=rows[89]["id"], engines=dict.fromkeys(versions, "pass"))
        self.assertTrue(workflows.summarize(rows, versions, False)["at_least_90_verified_copies"])
        self.assertFalse(workflows.summarize(rows, versions, True)["at_least_90_verified_copies"])
        with self.assertRaisesRegex(ValueError, "all 100"):
            workflows.summarize(rows[:90], versions, False)
        rows[0]["engines"]["firefox"] = "action_failed"
        result = workflows.summarize(rows, versions, False)
        self.assertEqual((result["verified_site_copies"], result["remaining_to_90"]), (89, 1))
        for row in rows[:90]:
            del row["engines"]["firefox"]
        self.assertEqual(workflows.summarize(rows, {"dashdom": "a"}, False)["verified_site_copies"], 0)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.plan = Path(folder.name) / "plan.json"
        self.html = b"<output id='answer'>before</output>"
        self.task = dict(id="www.python.org", target_id="answer", expected="private answer",
                         sha256=js_snapshots.digest(self.html))

    def write(self, *tasks):
        self.plan.write_text(json.dumps(dict(format=js_snapshots.FORMAT, tasks=tasks)), encoding="utf-8")

    def test_reject_ambiguous_and_unscoped_plans(self):
        for tasks in ((), (self.task, self.task), (dict(self.task, id="../www.python.org"),),
                      (dict(self.task, target_id="answer, title"),), (dict(self.task, sha256=""),),
                      (dict(self.task, expected=""),), (dict(self.task, url="other"),)):
            with self.subTest(tasks=tasks), self.assertRaises(ValueError):
                self.write(*tasks)
                js_snapshots.load_plan(self.plan, collect.sites())
        self.plan.write_text('{"tasks":[],"tasks":[]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            js_snapshots.load_plan(self.plan, collect.sites())

    def test_require_working_negative_control_and_script_result(self):
        for control, enabled, result in [
            ("pass", "pass", "already_static"), ("launch_failed", "pass", "control_failed"),
            ("timeout", "pass", "control_failed"), ("no_match", "timeout", "js_failed"),
            ("content_mismatch", "pass", "js_verified"), ("no_match", "pass", "js_verified")
        ]:
            self.assertEqual(js_snapshots.classify(control, enabled), result)

    @patch("js_snapshots.replay")
    @patch("js_snapshots.engines")
    def test_paired_reads_preserve_denominator_and_do_not_log_answers(self, engines, replay):
        self.write(self.task, dict(self.task, id="doc.rust-lang.org"), dict(self.task, id="go.dev"))
        (self.plan.parent / "www.python.org.html").write_bytes(self.html)
        (self.plan.parent / "doc.rust-lang.org.html").write_bytes(b"changed")
        server = replay.return_value.__enter__.return_value
        server.server_port = 4545
        engines.return_value = {"dashdom": Mock(version="A"), "firefox": Mock(version="B")}
        for adapter in engines.return_value.values():
            adapter.read.side_effect = [[], ["private answer"]]
        args = SimpleNamespace(trusted_plan=self.plan, dashdom=self.plan)
        report = js_snapshots.run(args)
        self.assertEqual(report["summary"]["selected"], 100)
        self.assertEqual(report["summary"]["available"], 1)
        self.assertEqual(report["summary"]["unavailable"],
                         {"not_planned": 97, "missing_or_invalid_file": 1, "digest_mismatch": 1})
        self.assertEqual(report["public_corpus_credit"], 0)
        self.assertEqual(report["summary"]["verified_by_all"], 1)
        self.assertTrue(js_snapshots.failed(report))
        self.assertNotIn("private answer", json.dumps(report))
        for adapter in engines.return_value.values():
            calls = adapter.read.call_args_list
            self.assertEqual([call.args[1]["javascript"] for call in calls], [False, True])
            self.assertEqual([call.args[0] for call in calls], ["http://127.0.0.1:4545/"] * 2)
            self.assertEqual(calls[1].args[1]["selector"], "body #answer:not(title)")
        result = js_snapshots.summarize(report["cases"], ["dashdom"])
        self.assertIsNone(result["verified_by_all"])


class CorpusTests(unittest.TestCase):
    @patch("collect.time.sleep")
    @patch("collect.get")
    @patch("collect.resolve")
    def test_transport_diagnostics_keep_secrets_out_of_reports(self, resolve, get, sleep):
        resolve.return_value = "1.1.1.1"
        for phase, category, error in (("resolve", "dns", socket.gaierror("private details")),
                                       ("robots", "timeout", TimeoutError("private details")),
                                       ("document", "reset", ConnectionResetError("private details"))):
            with self.subTest(phase=phase):
                resolve.side_effect = error if phase == "resolve" else None
                get.side_effect = [(404, None, None), error] if phase == "document" else [error]
                with self.assertRaises(collect.Unavailable) as caught:
                    collect.collect(collect.sites()[0])
                self.assertEqual(str(caught.exception), "transport_or_encoding_error")
                self.assertEqual(vars(caught.exception), dict(phase=phase, category=category))
        sleep.assert_called_once_with(2)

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
    audit = run.BASELINE.parents[1] / "site-audit"

    def first_report(self):
        return json.loads((self.audit / "v070-first.json").read_bytes())

    def test_first_attempt_preserves_the_interrupted_collection(self):
        first = self.first_report()
        result = score.score(first)
        self.assertEqual(result["attempted"], 100)
        self.assertEqual(result["carried_forward"], 0)
        self.assertEqual(result["available"], 32)
        self.assertEqual(result["unavailable"], {"document_http_301": 1, "transport_or_encoding_error": 67})
        self.assertEqual(result["ordered_text"]["results"], {"same": 32})
        self.assertEqual(result["ordered_text"]["dashdom_matches"], 1824)
        self.assertEqual(result["ordered_text"]["dashdom_nonempty"], 1635)
        self.assertEqual(result["since_static_replay_2"]["same_bytes"], 24)
        self.assertEqual(result["since_static_replay_2"]["same_bytes_changes"], [])
        self.assertEqual(sum(s["available"] == 0 for s in result["by_group"].values()), 6)
        for dimension in ("by_group", "by_requested_language", "by_original_selector"):
            stats = result[dimension].values()
            self.assertEqual([sum(s[k] for s in stats) for k in ("selected", "available", "frozen", "reviewed")],
                             [100, 32, 30, 32])
        for label, passed in [("frozen", 30), ("reviewed", 32)]:
            self.assertEqual(result[label]["dashdom_shortfall"], 90 - passed)
            self.assertEqual(result[label]["disagreements"], [])
            self.assertEqual(result[label]["engines"]["dashdom"], score.ratios(passed, 32, 100))
        self.assertEqual(result["broader_website_compatibility"], "not_measured")

    def test_invalid_fresh_observations_are_rejected(self):
        first = self.first_report()
        for change in [lambda r: r["cases"][0].update(sha256="z" * 64),
                       lambda r: r["cases"][0]["structure"].pop("edge"),
                       lambda r: r["cases"][0]["structure"]["dashdom"].update(text="page text"),
                       lambda r: r["cases"][0]["structure"]["chrome"].update(nonempty=101),
                       lambda r: r["cases"][0]["engines"]["dashdom"].update(elapsed_ms=-1),
                       lambda r: r["cases"][5].pop("reviewed_engines"),
                       lambda r: r["cases"][-1].update(carried_forward=True),
                       lambda r: r["cases"][-1].update(unavailable="skipped"),
                       lambda r: r["cases"][-1].update(phase="unknown", category="private"),
                       lambda r: r.update(structure_selector="title"),
                       lambda r: r.update(dashdom_sha256="bad")]:
            report = deepcopy(first)
            change(report)
            with self.assertRaises(ValueError):
                score.score(report)

    def test_recorded_follow_up_preserves_first_attempts_and_differences(self):
        recovery = json.loads((self.audit / "v070-recovery.json").read_bytes())
        first = self.first_report()
        result = score.score(recovery, first)
        self.assertEqual([r["id"] for r in recovery["cases"]], run.recovery_ids(first))
        self.assertEqual(result["first_attempt_credit"], 0)
        self.assertEqual(result["available"], 38)
        self.assertEqual(result["transport_details"], {"robots_certificate": 6, "document_reset": 1})
        self.assertEqual(result["ordered_text"]["results"], {"same": 36, "different": 2})
        self.assertEqual(set(result["ordered_text"]["exceptions"]), {"openlibrary.org", "www.wto.org"})
        for label, passed in [("frozen", 29), ("reviewed", 37)]:
            self.assertEqual(result[label]["disagreements"], [])
            self.assertEqual(result[label]["engines"]["dashdom"]["passed"], passed)
            self.assertNotIn("dashdom_shortfall", result[label])
        self.assertEqual(score.score(first)["frozen"]["dashdom_shortfall"], 60)

    def test_ordered_comparison_preserves_order_and_empty_matches(self):
        adapter = Mock()
        adapter.read.side_effect = [["A", "B", ""], ["B", "A", ""], [" A ", "B", ""], [], [""]]
        a, b, a2, empty, blank = [run.measure(adapter, "unused", {}, structure=True) for _ in range(5)]
        self.assertEqual(set(a), {"result", "matches", "nonempty", "text_sha256"})
        self.assertEqual((a["matches"], a["nonempty"]), (3, 2))
        self.assertEqual(score.compare_text(dict(dashdom=a, chrome=a2)), "same")
        self.assertEqual(score.compare_text(dict(dashdom=a, chrome=b)), "different")
        self.assertEqual(score.compare_text(dict(dashdom=a, chrome=b, edge=a)), "reference_disagreement")
        self.assertEqual(score.compare_text(dict(dashdom=a)), "no_reference")
        self.assertEqual(score.compare_text(dict(dashdom=a, chrome=dict(result="timeout"))), "engine_error")
        for result in [empty, blank]:
            self.assertEqual(score.compare_text(dict(dashdom=result, chrome=result)), "empty")

    @patch("run.time.sleep")
    @patch("run.collect")
    @patch("run.engines")
    def test_fresh_all_hosts_once_no_extra_requests_for_new_selector(self, engines, fetch, _sleep):
        adapter = Mock(version="test")
        adapter.read.side_effect = lambda url, case: [case["contains"]]
        engines.return_value = {"dashdom": adapter}
        fetch.return_value = ("text/html", b"<p>private page text</p>")
        report = run.run(SimpleNamespace(live=True, limit=100, fresh=True, dashdom=run.MANIFEST))
        self.assertEqual([c.args[0]["id"] for c in fetch.call_args_list], [c["id"] for c in collect.sites()])
        self.assertEqual(adapter.read.call_count, 100 + 11 + 100)
        self.assertNotIn("private page text", json.dumps(report))
        self.assertEqual(score.score(report)["ordered_text"]["results"], {"no_reference": 100})

    @patch("run.time.sleep")
    @patch("run.collect")
    @patch("run.engines", return_value={"dashdom": Mock(version="test")})
    def test_recovery_uses_only_early_errors_and_stops_on_repeated_failures(self, engines, fetch, _sleep):
        first = self.first_report()
        eligible = run.recovery_ids(first)
        self.assertEqual(len(eligible), 63)
        self.assertNotIn("docs.docker.com", eligible)
        self.assertNotIn("archlinux.org", eligible)
        self.assertNotIn("www.openbsd.org", eligible)
        self.assertNotIn("www.libreoffice.org", eligible)
        self.assertNotIn("www.rfc-editor.org", eligible)
        self.assertNotIn("www.python.org", eligible)
        first["dashdom_sha256"] = hashlib.sha256(run.MANIFEST.read_bytes()).hexdigest()
        engines.return_value = {k: Mock(version=v) for k, v in first["versions"].items()}
        before = deepcopy(first)
        fetch.side_effect = collect.Unavailable("transport_or_encoding_error", phase="resolve", category="dns")
        args = SimpleNamespace(live=True, limit=100, dashdom=run.MANIFEST)
        report = run.run(args, recovery=first)
        self.assertEqual([c.args[0]["id"] for c in fetch.call_args_list], eligible[:3])
        self.assertEqual(first, before)
        result = score.score(report, first)
        self.assertEqual(result["transport_details"], {"resolve_dns": 3})
        self.assertEqual((result["selected"], result["attempted"], result["unattempted"]), (63, 3, 60))
        self.assertEqual(result["first_attempt_credit"], 0)
        self.assertIsNone(result["selected_passes_required"])
        self.assertNotIn("at_least_90_pct_of_selected", result["frozen"]["engines"]["dashdom"])
        with self.assertRaises(ValueError):
            score.score(report)
        with self.assertRaises(ValueError):
            score.score({**report, "first_sha256": "0" * 64}, first)
        with self.assertRaises(ValueError):
            run.recovery_ids(report)

    def test_deployed_pages_have_no_public_corpus_credit(self):
        saved = json.loads((self.audit / "v070-project-pages.json").read_bytes())
        self.assertEqual(saved["source_pages"], project_pages.PAGES)
        self.assertEqual(saved["public_corpus_credit"], 0)
        self.assertEqual(saved["dashdom_sha256"], self.first_report()["dashdom_sha256"])
        self.assertEqual(saved["summary"], run.summarize(saved["cases"], saved["versions"]))
        self.assertEqual(saved["summary"]["dashdom"]["results"], {"pass": 2, "cli_error": 2})
        fixed = json.loads((self.audit / "project-pages-patched.json").read_bytes())
        self.assertNotEqual(saved["dashdom_sha256"], fixed["dashdom_sha256"])
        self.assertEqual(saved["source_pages"], fixed["source_pages"])
        self.assertEqual(saved["versions"], fixed["versions"])
        expected_ids = [(name, path) for name, _, path, _, _ in project_pages.TASKS]
        for report in (saved, fixed):
            self.assertEqual([(r["id"], r["path"]) for r in report["cases"]], expected_ids)
        self.assertEqual(fixed["summary"], run.summarize(fixed["cases"], fixed["versions"]))
        self.assertTrue(all(s["results"] == {"pass": 4} for s in fixed["summary"].values()))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for filename in project_pages.PAGES:
                (root / filename).write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "differs"):
                project_pages.pages(root)
            (root / "server.json").write_text('{"version":"1.2.3"}', encoding="utf-8")
            tasks = project_pages.current_tasks(root)
            self.assertIn("v1.2.3", tasks[0][-1])
            self.assertTrue(tasks[2][-1].endswith("/v1.2.3/dashdom-1.2.3.mcpb"))
            self.assertIn("v0.7.0", project_pages.TASKS[0][-1])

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
        self.assertEqual(len({case["id"] for case in cases}), 20)
        self.assertEqual(len(cases), 20)
        self.assertTrue(all(case["javascript"] and case["contains"]
                            for case in cases if case["group"] == "local_application"))

    def test_workflows_require_one_exact_computed_result(self):
        expected = {
            "superseded-search": "AbortError | Montréal",
            "history-roundtrip": "Archiv / Fahrplan",
            "changing-filters": "पुणे + दिल्ली | pune,delhi",
            "delegated-tabs": "Ofertas | 2 billetes",
            "load-more": "東京 → 京都 → 大阪",
        }
        workflows = [(case, html) for case, html in run.fixtures() if case.get("exact")]
        self.assertEqual({case["id"]: case["contains"] for case, _ in workflows}, expected)
        engine = Mock()
        for case, html in workflows:
            with self.subTest(workflow=case["id"]):
                answer = case["contains"]
                self.assertEqual(case["group"], "local_application")
                self.assertTrue(case["javascript"])
                self.assertNotIn(answer.encode(), html)
                engine.read.return_value = [answer]
                self.assertEqual(run.measure(engine, "local", case)["result"], "pass")
                for wrong in [[answer, answer], [answer + " stale"]]:
                    engine.read.return_value = wrong
                    self.assertEqual(run.measure(engine, "local", case)["result"], "content_mismatch")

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
