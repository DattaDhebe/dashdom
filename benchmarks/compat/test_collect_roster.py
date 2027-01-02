"""Offline tests only. Synthetic fixtures are never site evidence."""

import base64
import copy
from email.message import Message
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_roster as c
import roster as r
import roster_reference as ref
from test_roster import plan


SECRET = "private-content-marker"


def worker(row):
    answer = row["contains"] if "contains" in row else row["after"]
    return dict(robots_status=200, delay_ms=2000, blocked=0, truncated=False,
                javascript=dict(subrequests=2, blocked_by_robots=0, over_budget=0),
                pages=[dict(depth=0, url=c.wire_url(row), status=200,
                            control=dict(texts=[SECRET], initialized=True, script_candidates=2),
                            texts=[answer], title=SECRET, text=SECRET)])


class Collector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = plan()
        cls.pins, cls.cohorts = r.register(cls.plan)
        cls.row = cls.cohorts["legacy"][0]
        cls.scripted = cls.cohorts["scripted"][0]

    def setUp(self):
        self.report = c.report_for(self.pins, "legacy")
        # A mistaken launch or DNS request is a test failure.
        self.forbidden = []
        for module, name in ((socket, "getaddrinfo"), (socket, "create_connection"),
                             (subprocess, "Popen")):
            deny = patch.object(module, name, side_effect=AssertionError("Offline only"))
            self.forbidden.append(deny.start())
            self.addCleanup(deny.stop)

    def tearDown(self):
        for call in self.forbidden:
            call.assert_not_called()

    def test_offline_default_checks_registration_and_never_launches(self):
        with tempfile.TemporaryDirectory() as root, patch.object(c, "run_live") as run:
            path = Path(root) / "plan.json"
            path.write_text(json.dumps(self.plan))
            with patch("sys.stdout", new=io.StringIO()):
                c.main([str(path), self.pins["registration"]])
                c.main([str(path), self.pins["registration"], "--cohort", "interaction"])
            for args in ([str(path), "bad", "--live"],
                         [str(path), self.pins["registration"], "--live"],
                         [str(path), self.pins["registration"], "--cohort", "interaction", "--live"]):
                with self.assertRaises(SystemExit), patch("sys.stderr", new=io.StringIO()):
                    c.main(args)
            run.assert_not_called()

    def test_binary_hash_and_version_preflight(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "binary"
            path.write_bytes(b"native-v1")
            pins = copy.deepcopy(self.pins)
            pins["engines"]["dashdom"]["binary_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            c.verify(pins, {"dashdom": path})
            path.write_bytes(b"native-v2")
            with self.assertRaises(ValueError):
                c.verify(pins, {"dashdom": path})
        with patch.object(c.live, "command", return_value=Mock(returncode=0, stdout=b"dashdom 1.5.0\n")):
            self.assertEqual(c.native("binary", "1.5.0", None), {"ready": True})
            with self.assertRaises(ValueError):
                c.native("binary", "1.5.1", None)

    def test_unicode_seed_is_encoded_only_for_transport(self):
        row = next(row for row in self.cohorts["legacy"] if not row["url"].isascii())
        original = r.digest(row)
        self.assertIn("%E0%A4", c.wire_url(row))
        self.assertEqual(c.native_record(row, worker(row))["result"], "observed")
        self.assertEqual(original, r.digest(row))

    def test_no_launch_if_reservation_cannot_be_flushed(self):
        attempt = Mock()
        with self.assertRaises(OSError):
            c.collect(self.report, self.pins, self.cohorts, "legacy",
                      attempt, Mock(side_effect=OSError("disk")), 1)
        attempt.assert_not_called()

    def test_native_strict_flags_status_and_redaction(self):
        expected = worker(self.row)
        expected["pages"][0]["texts"] = [SECRET + " " + self.row["contains"].swapcase() + " " + SECRET]
        proc = Mock(returncode=0, stdout=json.dumps(expected))
        with patch.object(c.live, "command", return_value=proc) as run:
            record = c.native("binary", "1.5.0", self.row)
        args = run.call_args.args[1]
        self.assertEqual(args[:2], ["--allow-origin", "https://" + self.row["id"]])
        self.assertEqual(args[-len(c.live.OPTIONS):], c.live.OPTIONS)
        self.assertNotIn("--recover-scripts", args)
        self.assertEqual(r.outcome("legacy", self.row, record), "pass")
        self.assertNotIn(SECRET, json.dumps(record))
        self.assertFalse(record["static_match"])
        with patch.object(c.live, "command", side_effect=ValueError(SECRET)):
            self.assertEqual(c.invoke("dashdom", "binary", "1.5.0", self.row), {"result": "failed"})

    def test_native_disallows_unverified_and_recovered_evidence(self):
        data = worker(self.row)
        data["blocked"] = 1
        self.assertEqual(c.native_record(self.row, data), {"result": "denied"})
        data["blocked"] = 0
        data["javascript"]["over_budget"] = 1
        self.assertEqual(c.native_record(self.row, data), {"result": "partial"})
        data["javascript"]["over_budget"] = 0
        data["pages"][0]["error"] = "timeout"
        self.assertEqual(c.native_record(self.row, data), {"result": "timeout"})
        for update in ({"script_issues": {}}, {"url": "https://elsewhere.invalid/"},
                       {"attempt": 2}):
            data = worker(self.row)
            data["pages"][0].update(update)
            with self.assertRaises(ValueError):
                c.native_record(self.row, data)
        data = worker(self.row)
        data["pages"].insert(0, dict(url=self.row["url"], depth=0, status=302))
        data["pages"][1]["url"] += "news"
        self.assertEqual(c.native_record(self.row, data)["documents"], 2)

    def test_scripted_exact_control_and_request_counts(self):
        row = self.scripted
        self.assertEqual(c.selector(row), "body #receipt:not(title)")
        good = c.native_record(row, worker(row))
        self.assertEqual(r.outcome("scripted", row, good), "pass")
        self.assertEqual(r.outcome("scripted", row, dict(good, documents=2)), "requests")
        answer = [row["after"]]
        self.assertEqual(r.outcome("scripted", row, c.observation(row, answer, answer, 200, 1, 2)),
                         "control")
        for before, after, reason in (([], answer * 2, "miss"), ([], [SECRET], "miss"),
                                      ([SECRET] * 100, answer, "partial"), ([], ["x" * 1000], "partial")):
            self.assertEqual(c.observation(row, before, after, 200, 1, 2), {"result": reason})

    def test_all_frozen_legacy_limits_stay_unchanged(self):
        for row in self.cohorts["legacy"]:
            with self.subTest(site=row["id"]):
                self.assertEqual(c.native_options(row), c.live.OPTIONS)
                self.assertEqual(ref.request_limit(row), 8)

    def test_scripted_request_caps_apply_before_each_browser_read(self):
        original = list(c.live.OPTIONS)
        for limit in (0, 1, 6, 8):
            row = dict(self.scripted, documents=1, subrequests=limit)
            with self.subTest(limit=limit), patch.object(c.live, "command", return_value=Mock(returncode=1)) as run, \
                    patch.object(ref.collect, "resolve", return_value="192.0.2.1"), \
                    patch.object(ref.collect, "get", return_value=(404, "", b"")), \
                    patch.object(ref, "request", return_value={"headers": {"content-type": "text/html"}}) as get, \
                    patch.object(ref.time, "sleep") as wait:
                c.native("browser", "1.5.0", row)
                args = run.call_args.args[1]
                for option, value in (("--max-pages", "1"), ("--max-subrequests", str(limit))):
                    self.assertEqual(args.count(option), 1)
                    self.assertEqual(args[args.index(option) + 1], value)
                broker = ref.Transport(row)
                item = dict(url="https://" + row["id"] + "/app.js", method="GET", resource="script")
                for _ in range(limit):
                    broker.resource(item)
                with self.assertRaisesRegex(ValueError, "budget"):
                    broker.resource(item)
                self.assertEqual(get.call_count, 1 + limit)
                self.assertEqual(wait.call_count, 1 + limit)
        self.assertEqual(c.live.OPTIONS, original)

    def test_invalid_scripted_budget_stops_before_worker_or_dns(self):
        with patch.object(c.live, "command") as run, patch.object(ref.collect, "resolve") as resolve:
            for change in (dict(documents=0), dict(documents=True), dict(subrequests=-1),
                           dict(subrequests=9), dict(subrequests=False), dict(subrequests=1.0),
                           dict(contains="legacy")):
                row = dict(self.scripted, **change)
                with self.subTest(change=change):
                    with self.assertRaises(ValueError):
                        c.native("browser", "1.5.0", row)
                    with self.assertRaises(ValueError):
                        ref.Transport(row)
            run.assert_not_called()
            resolve.assert_not_called()

    def test_scripted_class_target_requires_real_scripts_and_exact_result(self):
        row = dict(self.scripted, target_css="div.quote:nth-child(4) small.author")
        del row["target_id"]
        data = worker(row)
        with patch.object(c.live, "command", return_value=Mock(returncode=0, stdout=json.dumps(data))) as run:
            record = c.native("browser", "1.5.0", row)
        args = run.call_args.args[1]
        self.assertEqual(args[args.index("--extract") + 1], "body div.quote:nth-child(4) small.author:not(title)")
        self.assertEqual(r.outcome("scripted", row, record), "pass")
        page = data["pages"][0]
        page["texts"] *= 2
        self.assertEqual(c.native_record(row, data), {"result": "miss"})
        page["texts"] = page["control"]["texts"] = [row["after"]]
        self.assertEqual(r.outcome("scripted", row, c.native_record(row, data)), "control")
        page["control"].update(texts=[], script_candidates=0)
        self.assertEqual(c.native_record(row, data), {"result": "failed"})
        del page["control"]["script_candidates"]
        with self.assertRaises(KeyError):
            c.native_record(row, data)

    def test_action_uses_pinned_request_count_and_redacts_both_states(self):
        task = self.cohorts["interaction"][0]
        original = list(c.live.OPTIONS)
        for prior in (task["before"], None):
            row = dict(task, before=prior)
            initial = [prior.replace(" ", "  ")] if prior else []
            data = dict(worker(row), observation=dict(clicks=1, network_sealed=True, initial=initial))
            proc = Mock(returncode=0, stdout=json.dumps(data))
            with patch.object(c.live, "command", return_value=proc) as run:
                record = c.native("browser", "1.5.0", row)
            args = run.call_args.args[1]
            self.assertEqual(args[args.index("--max-pages") + 1], "1")
            self.assertEqual(args[args.index("--max-subrequests") + 1], "2")
            self.assertIn("--observe-button=" + row["button"], args)
            self.assertIn("--expect-before=" + prior if prior else "--expect-absent", args)
            self.assertNotIn(row["after"], " ".join(args))
            self.assertEqual(r.outcome("interaction", row, record), "pass")
            self.assertEqual(record["before_sha256"], r.text_digest(prior))
            for private in (SECRET, task["before"], task["after"], task["button"]):
                self.assertNotIn(private, json.dumps(record, ensure_ascii=False))
        self.assertEqual(c.live.OPTIONS, original)

    def test_action_rejects_incomplete_or_unexpected_proof(self):
        row = self.cohorts["interaction"][0]
        proof = dict(initial=[row["before"]], clicks=1, network_sealed=True)
        data = worker(row)
        with self.assertRaises(ValueError):
            c.native_record(row, data)
        for change in (dict(clicks=True), dict(clicks=2), dict(network_sealed=1),
                       dict(initial=[]), dict(initial=[SECRET]), dict(initial=proof["initial"] * 2),
                       dict(initial=["x" * 1000]), dict(initial=None), dict(extra=SECRET)):
            with self.assertRaises(ValueError):
                c.native_record(row, dict(data, observation=dict(proof, **change)))
        with self.assertRaises(ValueError):
            c.native_record(self.scripted, dict(data, observation=proof))
        with self.assertRaises(ValueError):
            c.native_record(dict(row, subrequests=1), dict(data, observation=proof))
        for engine in r.ENGINES:
            self.assertEqual(c.invoke(engine, "binary", "1.5.0", dict(row, documents=2)),
                             {"result": "partial"})

    def test_action_interruption_consumes_the_reserved_attempt(self):
        report = c.report_for(self.pins, "interaction")
        journal = []
        with self.assertRaises(KeyboardInterrupt):
            c.collect(report, self.pins, self.cohorts, "interaction",
                      Mock(side_effect=KeyboardInterrupt), lambda p: journal.append(copy.deepcopy(p)), 1)
        self.assertEqual(journal[-1]["cases"][0]["observations"], {"dashdom": {"result": "failed"}})
        attempt = Mock(return_value={"result": "miss"})
        c.collect(journal[-1], self.pins, self.cohorts, "interaction", attempt, Mock(), 1)
        attempt.assert_called_once_with("dashdom", self.cohorts["interaction"][1])

    def test_lost_worker_is_consumed_before_restarting(self):
        journal = []
        save = lambda report: journal.append(copy.deepcopy(report))
        with self.assertRaises(KeyboardInterrupt):
            c.collect(self.report, self.pins, self.cohorts, "legacy",
                      Mock(side_effect=KeyboardInterrupt), save, 1)
        self.assertEqual(journal[-1]["cases"][0]["observations"], {"dashdom": {"result": "failed"}})
        attempt = Mock(return_value={"result": "miss"})
        c.collect(journal[-1], self.pins, self.cohorts, "legacy", attempt, save, 1)
        attempt.assert_called_once_with("dashdom", self.cohorts["legacy"][1])
        self.assertEqual(len(journal[-1]["cases"]), 2)

    def test_resume_rejects_holes_unknown_fields_and_different_identity(self):
        c.collect(self.report, self.pins, self.cohorts, "legacy",
                  Mock(return_value={"result": "failed"}), Mock(), 2)
        altered = copy.deepcopy(self.report)
        altered["cases"][0]["observations"]["dashdom"]["text"] = SECRET
        cases = self.report["cases"]
        for report in (altered, dict(self.report, cases=cases[::-1]), dict(self.report, attempt=2),
                       dict(self.report, registration=r.digest("other"))):
            with self.assertRaises(ValueError):
                c.validate(report, self.pins, self.cohorts, "legacy")
        cases[0]["observations"]["chrome"] = {"result": "failed"}
        with self.assertRaises(ValueError):
            c.validate(self.report, self.pins, self.cohorts, "legacy")

    def test_full_read_cohort_never_fills_missing_study_slots(self):
        def passing(engine, row):
            return c.native_record(row, worker(row))
        with patch.object(c.time, "sleep") as wait:
            c.collect(self.report, self.pins, self.cohorts, "legacy", passing, Mock(), 400)
            self.assertEqual(wait.call_count, 300)
        summary = r.score(self.plan, self.pins["registration"], [self.report])
        self.assertEqual((summary["planned"], summary["verified"], summary["gate_90"]), (300, 100, False))
        attempt = Mock()
        c.collect(self.report, self.pins, self.cohorts, "legacy", attempt, Mock(), 400)
        attempt.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux", "Linux directory fsync")
    def test_private_atomic_checkpoint_round_trip(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "report.json"
            c.collect(self.report, self.pins, self.cohorts, "legacy",
                      Mock(return_value={"result": "timeout"}), lambda report: c.persist(path, report), 1)
            self.assertEqual(r.read(path), self.report)
            self.assertEqual(os.stat(path).st_mode & 0o077, 0)

    def test_anonymous_https_get_filtered_response(self):
        with patch.object(ref, "HTTPSConnection") as factory:
            conn = factory.return_value
            response = conn.getresponse.return_value
            response.headers = Message()
            response.status = 200
            response.headers["Set-Cookie"] = SECRET
            response.headers["Content-Type"] = "text/html"
            response.headers["Content-Security-Policy"] = "default-src 'none'"
            response.read.return_value = b"page"
            data = ref.request("public.invalid", "192.0.2.1", "/path", "en")
            self.assertEqual(set(data["headers"]), {"content-type", "content-security-policy"})
            self.assertNotIn(SECRET, json.dumps(data))
            self.assertEqual(conn.request.call_args.args, ("GET", "/path"))
            self.assertEqual(set(conn.request.call_args.kwargs["headers"]),
                             {"User-Agent", "Accept-Language", "Accept-Encoding"})
            response.status = 302
            with self.assertRaises(ValueError):
                ref.request("public.invalid", "192.0.2.1", "/path", "en")

    def test_robots_before_document_and_each_asset(self):
        origin = "https://" + self.row["id"]
        rule = b"User-agent: *\nCrawl-delay: 4\nDisallow: /forbidden\n"
        with patch.object(ref.collect, "resolve", return_value="192.0.2.1"), \
                patch.object(ref.collect, "get", return_value=(200, "text/plain", rule)), \
                patch.object(ref, "request", return_value={"headers": {"content-type": "text/html"}}) as get, \
                patch.object(ref.time, "sleep") as wait:
            with self.assertRaises(ref.collect.Unavailable):
                ref.Transport(dict(self.row, url=origin + "/forbidden"))
            get.assert_not_called()
            broker = ref.Transport(self.row)
            item = dict(url=origin + "/news.js", method="GET", resource="script")
            broker.resource(item)
            self.assertEqual(wait.call_count, 2)
            wait.assert_called_with(4)
            self.assertEqual(get.call_args.args[:3], (self.row["id"], "192.0.2.1", "/news.js"))
            with self.assertRaises(ref.collect.Unavailable):
                broker.resource(dict(item, url=origin + "/forbidden/a"))
            for update in (dict(url="https://elsewhere.invalid/a"), dict(method="POST"),
                           dict(resource="document"), dict(url=origin + "//bad")):
                with self.assertRaises(ValueError):
                    broker.resource(dict(item, **update))
            broker.count = 8
            with self.assertRaises(ValueError):
                broker.resource(item)
            self.assertEqual(get.call_count, 2)

    def test_offline_policy_paces_document_and_each_allowed_kind_before_delivery(self):
        events = []
        row = dict(id="fixture.invalid", language="en", url="https://fixture.invalid/page",
                   documents=1, subrequests=3)
        rules = b"User-agent: *\nCrawl-delay: 2.5\nDisallow: /blocked\n"

        class Fixture(ref.RequestPolicy):
            def load(self, path, kind):
                events.append((path, kind))
                return {"headers": {"content-type": "text/html"}, "body": "cGFnZQ=="}

        with patch.object(ref.time, "sleep", side_effect=lambda delay: events.append(delay)), \
                patch.object(ref, "request", side_effect=AssertionError("Unexpected transport")):
            broker = Fixture(row, 200, "text/plain; charset=utf-8", rules, limit=3)
            self.assertEqual(base64.b64decode(broker.html["body"]), b"page")
            for kind in ("script", "fetch", "xhr"):
                broker.resource(dict(url="https://fixture.invalid/" + kind, method="GET", resource=kind))
            with self.assertRaises(ValueError):
                broker.resource(dict(url=row["url"], method="GET", resource="fetch"))
            self.assertEqual(events, [2.5, ("/page", "document"), 2.5, ("/script", "script"),
                                      2.5, ("/fetch", "fetch"), 2.5, ("/xhr", "xhr")])
            events.clear()
            broker = Fixture(row, 200, "text/plain", rules)
            with self.assertRaises(ref.collect.Unavailable):
                broker.resource(dict(url="https://fixture.invalid/blocked", method="GET", resource="script"))
            with self.assertRaises(ref.collect.Unavailable):
                Fixture(dict(row, url="https://fixture.invalid/blocked"), 200, "text/plain", rules)
            for code, mime in ((200, "text/html"), (503, "text/plain")):
                with self.assertRaises(ref.collect.Unavailable):
                    Fixture(row, code, mime, rules)
            self.assertEqual(events, [2.5, ("/page", "document")])

    def test_policy_limit_can_only_narrow_existing_budget(self):
        action = dict(self.scripted, button="Show", documents=1, subrequests=2)
        with patch.object(ref.RequestPolicy, "load", return_value={"headers": {"content-type": "text/html"}}) as load, \
                patch.object(ref.time, "sleep") as wait:
            for row, maximum in ((self.scripted, 2), (action, 2), (self.row, 8)):
                for invalid in (maximum + 1, True, 1.0, -1):
                    with self.subTest(limit=invalid), self.assertRaises(ValueError):
                        ref.RequestPolicy(row, 404, "", b"", limit=invalid)
            load.assert_not_called()
            wait.assert_not_called()
            for limit, expected in ((None, 2), (2, 2), (1, 1), (0, 0)):
                broker = ref.RequestPolicy(action, 410, "", b"", limit=limit)
                self.assertEqual(broker.limit, expected)
            with self.assertRaises(ValueError):
                broker.resource(dict(url=action["url"], method="GET", resource="script"))
            self.assertEqual(wait.call_count, 4)
            wait.assert_called_with(2)

    def test_only_script_routes_can_admit_an_inline_filename(self):
        with patch.object(ref.collect, "resolve", return_value="192.0.2.1"), \
                patch.object(ref.collect, "get", return_value=(404, "", b"")), \
                patch.object(ref, "request", return_value={"headers": {"content-type": "text/html"}}) as get, \
                patch.object(ref.time, "sleep"):
            broker = ref.Transport(self.row)
            self.assertEqual(get.call_args.kwargs, {"script": False})
            for kind in ("script", "fetch", "xhr"):
                broker.resource(dict(url="https://" + self.row["id"] + "/app.js", method="GET", resource=kind))
                get.assert_called_with(self.row["id"], "192.0.2.1", "/app.js", self.row["language"],
                                       script=kind == "script")

    def test_version_mismatch_never_creates_transport(self):
        proc = Mock(stdout=io.BytesIO(b'{"version":"1.2.3"}\n'))
        with patch.object(ref, "Transport") as broker, self.assertRaises(ValueError):
            ref.exchange(proc, "2.0.0", self.row)
        broker.assert_not_called()

    def test_activity_requires_both_network_and_dom_quiet(self):
        page = Mock()
        state = ref.Activity(page)
        def with_request(script):
            state.start("one")
            state.finish("one")
            page.evaluate.side_effect = None
            page.evaluate.return_value = True
            return True
        page.evaluate.side_effect = with_request
        self.assertTrue(state.settled())
        self.assertEqual(page.evaluate.call_count, 2)
        page.evaluate.return_value = False
        self.assertFalse(state.settled())

    def test_reference_reuses_only_control_bytes_without_route_passthrough(self):
        browser = Mock()
        contexts = [Mock(), Mock()]
        browser.new_context.side_effect = contexts
        task = dict(row=self.row, document=dict(body=base64.b64encode(b"same").decode(), headers={}))
        for context in contexts:
            page = context.new_page.return_value
            page.url = self.row["url"]
            def navigate(url, ctx=context, p=page, **kwargs):
                route = Mock()
                route.request = Mock(url=url, frame=p.main_frame, method="GET", resource_type="document")
                ctx.route.call_args.args[1](route)
                route.fulfill.assert_called_once_with(status=200, body=b"same", headers={})
                route.continue_.assert_not_called()
                return Mock(status=200)
            page.goto.side_effect = navigate
        with patch.object(ref.Reference, "texts", side_effect=[[SECRET], [self.row["contains"]]]):
            observed = ref.reference(browser, task)
        self.assertEqual(r.outcome("legacy", self.row, observed), "pass")
        self.assertEqual([call.kwargs["java_script_enabled"] for call in browser.new_context.call_args_list],
                         [False, True])
        for context in contexts:
            context.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
