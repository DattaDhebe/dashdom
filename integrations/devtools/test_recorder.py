"""Offline checks. Supply a native binary for a single loopback session."""
from copy import deepcopy
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import sys
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "clients")]
from dashdom import DashDOM, DashDOMError
from dashdom_devtools import LoopbackServer
from recorder import MAX_EVENTS, MAX_TRACE_BYTES, Recorder, load_trace, validate_trace

SECRET = "private-marker"
BINARY = None
REQUIRE = set()


class Tab:
    def __init__(self, extended=True):
        properties = {"timing": {}, "console": {}} if extended else {}
        self.browser = SimpleNamespace(tools=[
            {"name": "dashdom_history", "inputSchema": {"properties": {"redirects": {}}}},
            {"name": "dashdom_network", "inputSchema": {"properties": properties}},
            {"name": "dashdom_snapshot", "inputSchema": {"properties": {"structure": {}} if extended else {}}},
        ])
        self.structure = dict(nodes=[dict(tag="html", parent=None), dict(tag="body", parent=0),
                                     dict(tag="button", parent=1), dict(tag="other", parent=1)],
                              truncated=False)
        self.document = 700007
        self.revision = 900009
        self.calls = []
        self.stale = False
        self.moved = False

    def call(self, tool, **args):
        self.calls.append((tool, args))
        if tool == "dashdom_history":
            return {"document_id": self.document, "redirects": [{"url": SECRET}], "entries": [{"url": SECRET}]}
        if tool == "dashdom_network":
            events = []
            if args["after"] == 0:
                events = [
                    dict(id=12, kind="Fetch", method="GET", status=200, cancelled=False, url=SECRET,
                         start_us=200, duration_us=200),
                    dict(id=13, kind="XHR", method="POST", status=None, cancelled=True, url=SECRET,
                         start_us=10, duration_us=490),
                ]
            return dict(document_id=self.document, events=events, cursor=13, elapsed_us=600,
                        console={"entries": [dict(id=7, level="warn", argc=2, text=SECRET)], "dropped": 6},
                        scheduled=True, truncated=not args["after"])
        if tool == "dashdom_snapshot":
            page = dict(url=SECRET, title=SECRET, status=200, revision=self.revision, elements=[{"value": SECRET}])
            if self.structure is not None:
                page["structure"] = self.structure
            return page
        if tool == "dashdom_changes":
            if self.stale:
                raise DashDOMError(SECRET, {"code": "stale_reference", "stage": "interaction"})
            return dict(elements=[SECRET], removed=[], text=SECRET, revision=self.revision - int(self.moved))
        if tool == "dashdom_click":
            raise DashDOMError(SECRET, {"code": "timeout", "stage": "wait", "hint": SECRET})
        if tool == SECRET:
            raise DashDOMError(SECRET, {"code": SECRET, "stage": SECRET})
        return {"url": SECRET, "text": SECRET}


class RecorderTests(unittest.TestCase):
    def test_call_forwards_once_and_propagates_errors_without_recording_payloads(self):
        tab = Tab()
        with patch("recorder.monotonic_ns", side_effect=[1000, 5000, 14000, 15000, 17000, 25000, 30000]):
            recorder = Recorder(tab)
            result = recorder.call("dashdom_fill", value=SECRET)
            self.assertEqual(result["text"], SECRET)
            with self.assertRaisesRegex(DashDOMError, SECRET):
                recorder.call("dashdom_click", element_ref=SECRET)
            with self.assertRaises(DashDOMError):
                recorder.call(SECRET)
        self.assertEqual(len(tab.calls), 3)
        self.assertNotIn(SECRET, recorder.dumps())
        first, second, third = recorder.trace()["events"]
        self.assertEqual((first["at_us"], first["duration_us"], first["ok"]), (13, 9, True))
        self.assertEqual((second["code"], second["stage"], second["ok"]), ("timeout", "wait", False))
        self.assertEqual((third["tool"], third["code"], third["stage"]), ("other", "unknown", "client"))

    def test_observe_deduplicates_per_document_and_projects_only_safe_values(self):
        tab = Tab()
        recorder = Recorder(tab, sample_process=False)
        sample = recorder.observe()
        self.assertEqual((sample["document"], sample["revision"], sample["console_dropped"]), (1, 1, 6))
        self.assertIsNone(sample["changed"])
        self.assertTrue(sample["truncated"])
        self.assertIsNone(sample["cpu_us"])
        tab.revision += 400
        diff = recorder.observe()
        self.assertEqual((diff["revision"], diff["changed"], diff["text_changed"]), (2, 1, True))
        tab.stale = True
        self.assertIsNone(recorder.observe()["changed"])
        tab.stale, tab.moved = False, True
        self.assertIsNone(recorder.observe()["changed"])
        tab.document += 42
        reset = recorder.observe()
        self.assertEqual((reset["document"], reset["revision"], reset["changed"]), (2, 1, None))
        polls = [args for tool, args in tab.calls if tool == "dashdom_network"]
        self.assertEqual([args["after"] for args in polls], [0, 13, 13, 13, 0])
        self.assertTrue(all(args["timing"] and args["console"] for args in polls))
        events = load_trace(recorder.dumps().encode())["events"]
        requests = [e for e in events if e["kind"] == "request"]
        self.assertEqual([e["id"] for e in requests], [12, 13, 12, 13])
        self.assertEqual([e["start_us"] for e in requests], [200, 10, 200, 10])
        self.assertTrue(requests[1]["cancelled"])
        console = [e for e in events if e["kind"] == "console"]
        self.assertEqual([(e["id"], e["document"], e["argc"]) for e in console], [(7, 1, 2), (7, 2, 2)])
        for marker in (SECRET, '"url"', "700007", "900009"):
            self.assertNotIn(marker, recorder.dumps())

    def test_old_worker_and_bounded_eviction(self):
        tab = Tab(extended=False)
        recorder = Recorder(tab, max_events=2, structure=True)
        sample = recorder.observe()
        self.assertNotIn("structure", sample)
        self.assertIn(("dashdom_snapshot", {}), tab.calls)
        self.assertIsNone(sample["console_dropped"])
        self.assertIsNone(sample["rss_bytes"])
        self.assertEqual(tab.calls[-1], ("dashdom_network", {"document_id": tab.document, "after": 0}))
        trace = recorder.trace()
        self.assertEqual(trace["dropped"], 1)
        request = trace["events"][0]
        for key in ("start_us", "duration_us", "elapsed_us"):
            self.assertIsNone(request[key])
        request["resource"] = SECRET
        self.assertNotIn(SECRET, recorder.dumps())
        recorder.call("dashdom_text")
        self.assertEqual(recorder.trace()["dropped"], 2)

    def test_structure_requires_opt_in_and_retains_independent_copies(self):
        tab = Tab()
        self.assertNotIn("structure", Recorder(tab).observe())
        self.assertIn(("dashdom_snapshot", {}), tab.calls)
        with self.assertRaises(ValueError):
            Recorder(tab, structure="false")
        recorder = Recorder(tab, structure=True)
        sample = recorder.observe()
        self.assertIn(("dashdom_snapshot", {"structure": True}), tab.calls)
        self.assertEqual(sample["structure"], tab.structure)
        original = recorder.dumps()
        self.assertNotIn(SECRET, original)
        trace = recorder.trace()
        validated = validate_trace(trace)
        sample["structure"]["nodes"][1]["tag"] = SECRET
        trace["events"][-1]["structure"]["nodes"].clear()
        tab.structure["nodes"][0]["tag"] = SECRET
        self.assertEqual(recorder.dumps(), original)
        self.assertEqual(validated, load_trace(original))
        tab.structure = None
        self.assertNotIn("structure", recorder.observe())

    def test_structure_checks_preorder_depth_and_strict_schema(self):
        tab = Tab()
        root = dict(tag="html", parent=None)
        chain = [root] + [dict(tag="div", parent=i) for i in range(31)]
        tab.structure = dict(nodes=chain, truncated=True)
        recorder = Recorder(tab, structure=True)
        self.assertEqual(recorder.observe()["structure"], tab.structure)
        trace = recorder.trace()
        bad_nodes = [
            [], [root] * 2, [dict(root, tag="body")], [dict(root, parent=0)],
            [dict(root, text=SECRET)], [dict(root, tag=SECRET)], [dict(root, tag="HTML")],
            [root, dict(tag="p", parent=False)], [root, dict(tag="p", parent=1)],
            [root, dict(tag="p", parent=-1)], [root, dict(tag="input", parent=0), dict(tag="p", parent=1)],
            [root, dict(tag="p", parent=0), dict(tag="p", parent=0), dict(tag="div", parent=1)],
            chain + [dict(tag="span", parent=31)], [root] + [dict(tag="p", parent=0)] * 128,
        ]
        invalid = [None, {}, dict(tab.structure, truncated=1), dict(tab.structure, text=SECRET)]
        invalid.extend(dict(nodes=nodes, truncated=False) for nodes in bad_nodes)
        for i, tree in enumerate(invalid):
            bad = deepcopy(trace)
            bad["events"][-1]["structure"] = tree
            with self.subTest(case=i), self.assertRaisesRegex(ValueError, "^Invalid DashDOM trace$"):
                load_trace(json.dumps(bad))
        bad = deepcopy(trace)
        bad["events"][0]["structure"] = tab.structure
        with self.assertRaises(ValueError):
            validate_trace(bad)
        tab.document += 1
        tab.structure = dict(nodes=[dict(root, value=SECRET)], truncated=False)
        with self.assertRaisesRegex(ValueError, "^Invalid DashDOM trace$"):
            recorder.observe()
        self.assertEqual(recorder.trace(), trace)

    def test_trace_evicts_oldest_structures_at_byte_limit(self):
        tab = Tab()
        tab.structure = dict(nodes=[dict(tag="html", parent=None)] + [dict(tag="section", parent=0)] * 127,
                             truncated=True)
        recorder = Recorder(tab, structure=True, sample_process=False)
        for _ in range(250):
            tab.revision += 1
            recorder.observe()
        raw = recorder.dumps()
        self.assertLessEqual(len(raw), MAX_TRACE_BYTES)
        trace = load_trace(raw)
        rows = trace["events"]
        self.assertGreater(trace["dropped"], 3)  # Two requests and a console event preceded the samples.
        self.assertEqual(trace["dropped"] + len(rows), 253)
        self.assertEqual([row["revision"] for row in rows], list(range(251 - len(rows), 251)))
        with self.assertRaises(ValueError):
            validate_trace(dict(trace, events=[rows[0]] + rows))

    def test_byte_limit_accounts_for_separators_and_new_counter_digits(self):
        recorder = Recorder(Tab())
        with patch.object(recorder, "_now", return_value=1):
            for _ in range(2):
                recorder.call("dashdom_text")
            limit = len(recorder.dumps())
            with patch("recorder.MAX_TRACE_BYTES", limit):
                for _ in range(9):
                    recorder.call("dashdom_text")
                self.assertEqual(len(recorder.dumps()), limit)
                self.assertEqual(recorder.trace()["dropped"], 9)
                recorder.call("dashdom_text")
                self.assertEqual(recorder.trace()["dropped"], 11)
                self.assertEqual(len(recorder.trace()["events"]), 1)

    def test_untrusted_traces_reject_extra_fields_and_inconsistent_timing(self):
        recorder = Recorder(Tab())
        recorder.observe()
        recorder.call("dashdom_snapshot")
        trace = recorder.trace()
        self.assertEqual(load_trace(recorder.dumps()), trace)
        for index, changes in [
            (0, {"url": SECRET}), (0, {"resource": SECRET}), (0, {"method": "PUT"}),
            (0, {"elapsed_us": 250}), (0, {"start_us": None}), (0, {"duration_us": -1}),
            (0, {"status": True}), (0, {"cancelled": True}), (0, {"id": 13}),
            (1, {"elapsed_us": 550}), (2, {"level": SECRET}), (2, {"argc": False}),
            (3, {"controls": 101}), (3, {"rss_bytes": SECRET}), (3, {"console_dropped": -1}),
            (3, {"text_changed": True}), (4, {"tool": SECRET}), (4, {"stage": SECRET}),
            (4, {"duration_us": 2**54}), (4, {"duration_us": 0.5}), (4, {"ok": 1}),
        ]:
            bad = deepcopy(trace)
            bad["events"][index].update(changes)
            with self.subTest(index=index, changes=changes), self.assertRaises(ValueError):
                load_trace(json.dumps(bad))
        event = trace["events"][2]
        for bad in [dict(trace, extras=[]), dict(trace, schema=True), dict(trace, dropped=-1),
                    dict(trace, events=[event, event]), dict(trace, events=[event] * (MAX_EVENTS + 1)),
                    dict(trace, events=[dict(event, at_us=2), dict(event, at_us=1, id=9)])]:
            with self.assertRaises(ValueError):
                validate_trace(bad)
        for raw in [b"\xff", "[" * 5000, " " * (MAX_TRACE_BYTES + 1),
                    '{"schema":1,"schema":1,"dropped":0,"events":[]}', '{"events":[NaN]}']:
            with self.assertRaises(ValueError):
                load_trace(raw)


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        if self.path == "/start":
            self.send_response(302)
            self.send_header("Location", "/private-marker?token=private-marker")
            self.end_headers()
            return
        body = b"""<title>private-marker</title><button>private-marker</button><p id="status">pending</p>
        <script>
          console.warn("private-marker", 123);
          document.querySelector("button").onclick = () => {
            fetch("/private-marker-data?key=private-marker").then(r => r.text()).then(text => {
              document.querySelector("button").remove();
              document.querySelector("#status").textContent = text;
              console.info(text);
            });
          };
        </script>"""
        if self.path.startswith("/private-marker-data"):
            body = b"ready-private-marker"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class LiveTests(unittest.TestCase):
    def test_sdk_loopback(self):
        if BINARY is None:
            self.skipTest("Supply a matching native binary")
        with LoopbackServer(Fixture) as site:
            site.requests = []
            origin = f"http://127.0.0.1:{site.server_port}"
            thread = Thread(target=site.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                with DashDOM(BINARY, allow_private_network=True, allow_origins=[origin]) as browser:
                    recorder = Recorder(browser.tab(SECRET), structure=True)
                    recorder.call("dashdom_navigate", url=origin + "/start")
                    initial = recorder.observe()
                    self.assertEqual((initial["controls"], initial["redirects"]), (1, 1))
                    recorder.call("dashdom_click", target={"role": "button", "name": SECRET})
                    recorder.call("dashdom_wait", selector="#status", text="ready-private-marker")
                    updated = recorder.observe()
                    self.assertEqual((updated["removed"], updated["text_changed"]), (1, True))
                    self.assertEqual(recorder.observe()["revision"], updated["revision"])
                    with self.assertRaises(DashDOMError):
                        recorder.call("dashdom_wait", selector="#private-marker", timeout_ms=50)
                    recorder.call("dashdom_navigate", url=origin + "/plain", javascript=False)
                    last = recorder.observe()
                    self.assertEqual((last["document"], last["revision"], last["changed"]), (2, 1, None))
            finally:
                site.shutdown()
                thread.join(timeout=5)
        self.assertEqual(site.requests, ["/start", "/private-marker?token=private-marker",
                                        "/private-marker-data?key=private-marker", "/plain"])
        raw = recorder.dumps()
        self.assertNotIn(SECRET, raw)
        self.assertNotIn("127.0.0.1", raw)
        events = load_trace(raw)["events"]
        request, = [e for e in events if e["kind"] == "request"]
        self.assertEqual((request["status"], request["resource"]), (200, "Fetch"))
        self.assertEqual([e["code"] for e in events if e["kind"] == "call" and not e["ok"]], ["timeout"])
        if "usage" in REQUIRE:
            self.assertGreater(initial["rss_bytes"], 0)
            self.assertGreaterEqual(last["cpu_us"], initial["cpu_us"])
        if "timing" in REQUIRE or request["start_us"] is not None:
            self.assertGreater(request["elapsed_us"], 0)
            self.assertLessEqual(request["start_us"] + request["duration_us"], request["elapsed_us"])
        if "console" in REQUIRE or initial["console_dropped"] is not None:
            console = [e for e in events if e["kind"] == "console"]
            self.assertEqual([(e["level"], e["argc"]) for e in console], [("warn", 2), ("info", 1)])
            self.assertEqual(initial["console_dropped"], 0)
        if "structure" in REQUIRE or "structure" in initial:
            for sample, has_button in ((initial, True), (updated, False), (last, True)):
                self.assertIn("structure", sample)
                self.assertFalse(sample["structure"]["truncated"])
                tags = [node["tag"] for node in sample["structure"]["nodes"]]
                self.assertEqual("button" in tags, has_button)
                self.assertIn("p", tags)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        BINARY = Path(sys.argv.pop(1)).resolve(strict=True)
    for feature in ("usage", "timing", "console", "structure"):
        flag = "--require-" + feature
        if flag in sys.argv:
            sys.argv.remove(flag)
            REQUIRE.add(feature)
    if REQUIRE and not BINARY:
        raise SystemExit("Supply a native binary before --require-* options")
    unittest.main()
