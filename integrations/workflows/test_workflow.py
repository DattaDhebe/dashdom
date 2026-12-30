"""Pass an absolute DashDOM executable path to add native loopback tests."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Thread
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "clients")]
from read_workflow import DashDOMError, PlanError, ReadWorkflow

ORIGIN = "https://example.org"
URL = ORIGIN + "/staff-only-name"
STEP = {"id": 1, "slot": "guide"}
BINARY = None


def plan(*steps):
    return json.dumps({"version": 1, "steps": steps})


def workflow(**options):
    return ReadWorkflow({"guide": URL}, allow_origins=[ORIGIN], selectors={"heading": "#private-title"},
                        queries={"phrase": "private search"}, **options)


class WorkflowTests(unittest.TestCase):
    @patch("read_workflow.read_page")
    def test_record_is_canonical_and_contains_only_public_choices(self, read):
        client = workflow(binary="private-binary")
        raw = plan(dict(STEP, selector="heading", query="phrase"), dict(STEP, id=2, format="table"))
        record = client.record(raw.encode())
        self.assertEqual(client.validate(record), {"ok": True, "steps": 2})
        self.assertEqual(client.record(record), record)
        self.assertEqual(client.record(json.dumps(json.loads(raw), indent=3)), record)
        first, second = json.loads(record)["steps"]
        self.assertEqual(first, dict(STEP, format="page", selector="heading", query="phrase",
                                     offset=0, limit=4000))
        self.assertEqual(second, dict(STEP, id=2, format="table", offset=0, limit=10, index=0))
        metadata = record + json.dumps(client.schema())
        for private in ("https", "example.org", "staff-only-name", "private", "allow_origins"):
            self.assertNotIn(private, metadata)
        read.assert_not_called()

    @patch("read_workflow.read_page")
    def test_reject_entire_plan_before_any_read(self, read):
        client = workflow()
        bad = [
            "", b"\xff", " " * 8193, '"' + "東" * 2800 + '"', "[" * 3000, "{}",
            '{"version":1,"version":1,"steps":[]}',
            '{"version":1,"steps":[{"id":1,"slot":"guide","slot":"guide"}]}',
            '{"version":true,"steps":[{"id":1,"slot":"guide"}]}',
            plan(), plan(*[dict(STEP, id=i) for i in range(1, 10)]), plan(STEP, STEP),
            plan(STEP, None), plan({"slot": "guide"}), plan({"id": 2}),
        ]
        for fields in (dict(url=URL), dict(slot=URL), dict(id="text"), dict(id=True), dict(slot="missing"),
                       dict(action="click"), dict(javascript=False), dict(binary="private-binary"),
                       dict(allow_origins=[ORIGIN]), dict(path="private-file"), dict(profile_dir="profile"),
                       dict(query="private search"), dict(selector="#private-title"), dict(format="full"),
                       dict(limit=0), dict(limit=4001), dict(limit=True), dict(offset=2.0), dict(offset=-1),
                       dict(index=0), dict(format="article", limit=21), dict(format="table", index=32),
                       dict(format="table", query="phrase"), dict(format="article", selector="heading"),
                       dict(query="phrase", limit=3)):
            bad.append(plan(STEP, {**STEP, "id": 2, **fields}))
        for index, raw in enumerate(bad):
            with self.subTest(case=index):
                diagnostic = client.validate(raw)
                self.assertFalse(diagnostic["ok"])
                with self.assertRaises(PlanError) as error:
                    client.record(raw)
                self.assertEqual(error.exception.diagnostic, diagnostic)
                self.assertEqual(json.loads(client.replay(raw)), diagnostic)
                self.assertNotIn("private", json.dumps(diagnostic))
                self.assertNotIn(ORIGIN, json.dumps(diagnostic))
        read.assert_not_called()

    def test_host_policy_is_required(self):
        for origins in (None, [], [ORIGIN] * 65, [ORIGIN + "/page"], ["https://other.example"],
                        [ORIGIN + ":8888"], ["http://example.org"]):
            with self.assertRaises(ValueError):
                ReadWorkflow({"guide": URL}, allow_origins=origins)
        for config in (dict(allow_private_network=1), dict(https_only="no"), dict(binary=""),
                       dict(binary=b"other"), dict(binary="x\x00y"),
                       dict(max_response_bytes=0), dict(max_response_bytes=262145)):
            with self.assertRaises(ValueError):
                workflow(**config)

    @patch("read_workflow.read_page")
    def test_bindings_are_snapshotted_and_never_come_from_the_plan(self, read):
        origins, slots = [ORIGIN], {"guide": URL}
        selectors, queries = {"heading": "h1"}, {"phrase": "train"}
        client = ReadWorkflow(slots, allow_origins=origins, selectors=selectors, queries=queries)
        origins.clear()
        slots.clear()
        selectors.clear()
        queries.clear()
        read.return_value = {"status": 200, "text": "train"}
        data = json.loads(client.replay(plan(dict(STEP, selector="heading", query="phrase"))))
        self.assertEqual(data["results"], [{"id": 1, "data": read.return_value}])
        read.assert_called_once_with(URL, binary=None, allow_origins=(ORIGIN,), https_only=True,
                                     allow_private_network=False, format="page", offset=0, limit=4000,
                                     selector="h1", query="train")

    @patch("read_workflow.read_page")
    def test_budget_includes_envelope_and_utf8_bytes(self, read):
        read.return_value = {"status": 200, "text": "東" * 80}
        raw = plan(STEP, dict(STEP, id=2))
        response = workflow().replay(raw)
        size = len(response.encode())
        self.assertGreater(size, len(response))
        self.assertEqual(response, workflow(max_response_bytes=size).replay(raw))
        read.reset_mock()
        result = workflow(max_response_bytes=size - 1).replay(plan(STEP, dict(STEP, id=2), dict(STEP, id=3)))
        self.assertEqual(json.loads(result), {"ok": False, "error": {"step": 2, "code": "response_too_large"}})
        self.assertEqual(read.call_count, 2)

    @patch("read_workflow.read_page")
    def test_failures_drop_prior_results_and_do_not_retry(self, read):
        for failure, code in [(DashDOMError(URL, {"code": URL}), "read_failed"), (OSError(URL), "read_failed"),
                              (DashDOMError(URL, {"code": "timeout"}), "timeout"),
                              ({"status": 404, "url": URL}, "http_status")]:
            read.reset_mock()
            read.side_effect = [{"status": 200, "text": "private page"}, failure]
            result = workflow().replay(plan(STEP, dict(STEP, id=2), dict(STEP, id=3)))
            self.assertEqual(json.loads(result), {"ok": False, "error": {"step": 2, "code": code}})
            self.assertEqual(read.call_count, 2)


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Cookie")))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", self.server.other + "/blocked")
            self.end_headers()
            return
        data = ('<title>Board</title><article><h1>Schedule</h1><p id="route">Train 57</p></article>'
                '<table><tr><th>City</th></tr><tr><td>東京</td></tr></table>'
                '<script>document.querySelector("#route").textContent="changed"</script>').encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Set-Cookie", "sample=one")
        self.end_headers()
        self.wfile.write(data)


class NativeTests(unittest.TestCase):
    def test_record_read_and_replay(self):
        if BINARY is None:
            self.skipTest("Supply a matching DashDOM executable")
        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as site, \
                ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as other:
            origin = f"http://127.0.0.1:{site.server_port}"
            site.other = f"http://127.0.0.1:{other.server_port}"
            threads = []
            for server in (site, other):
                server.requests = []
                thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
                thread.start()
                threads.append(thread)
            try:
                client = ReadWorkflow({"guide": origin + "/board", "away": origin + "/redirect"},
                                      allow_origins=[origin], selectors={"line": "#route"},
                                      queries={"number": "Train 57"}, binary=BINARY, https_only=False,
                                      allow_private_network=True)
                record = client.record(plan(dict(STEP, selector="line", query="number"),
                                            dict(STEP, id=2, format="article"),
                                            dict(STEP, id=3, format="table")))
                self.assertEqual(site.requests, [])
                for value in (origin, "#route", "Train 57"):
                    self.assertNotIn(value, record)
                for _ in range(2):
                    response = json.loads(client.replay(record))
                    self.assertTrue(response["ok"], response.get("error"))
                    page, article, table = [item["data"] for item in response["results"]]
                    self.assertEqual(page["matches"][0]["text"], "Train 57")
                    self.assertIsNotNone(page["match_offset"])
                    self.assertEqual(article["blocks"][0]["text"], "Schedule")
                    self.assertEqual(table["rows"], [["東京"]])
                failed = client.replay(plan(dict(STEP, slot="away"), dict(STEP, id=2)))
                self.assertEqual(json.loads(failed), {"ok": False, "error": {"code": "policy", "step": 1}})
                self.assertEqual(site.requests, [("/board", None)] * 6 + [("/redirect", None)])
                self.assertEqual(other.requests, [])
            finally:
                for server in (site, other):
                    server.shutdown()
                for thread in threads:
                    thread.join(timeout=5)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        BINARY = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
