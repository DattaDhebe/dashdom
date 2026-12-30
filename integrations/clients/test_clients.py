"""Test both clients offline. Supply a source build to add a real loopback workflow."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir
from http.server import BaseHTTPRequestHandler
from io import BytesIO
from queue import Empty
from threading import Event, Thread
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "benchmarks"))
sys.path.insert(0, str(HERE))
from dashdom import DashDOM, DashDOMError, read_page
from fixture_http import LoopbackServer


# Both clients run python mcp using a private working directory for this test.
SERVER = r'''
import json,sys
pages = {}
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    method = msg["method"]
    if method == "initialize":
        result = {"protocolVersion":msg["params"]["protocolVersion"]}
    elif method == "tools/list":
        schema = {"properties":{"idle_ms": {}, "view":{"enum":["text","overview"]}}}
        result = {"tools":[{"name":"dashdom_navigate","inputSchema":schema}]}
    else:
        params = msg["params"]
        name, args = params["name"], params["arguments"]
        tab = args["session_id"]
        if name == "dashdom_navigate":
            pages[tab] = args["url"]
        elif name == "dashdom_close_session":
            pages.pop(tab, None)
        output = {"url":pages[tab], "args":args,"text":"secret-content"} if tab in pages else {"closed":True}
        result = {"structuredContent":output}
        if name == "dashdom_invalid":
            result = {"isError":True,"structuredContent":{"error":"failed","diagnostic":{"code":"test"}}}
    print(json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":result}),flush=True)
'''


class Clients(unittest.TestCase):
    def test_source_default_and_explicit_launch_arguments(self):
        origins = ["HTTPS://Example.org:443/", "https://[::1]:8080"]
        explicit = Path("trusted folder") / "my dashdom"
        for options, command in [
            ({}, ["dashdom", "mcp"]),
            (dict(binary=explicit, https_only=True, allow_origins=origins,
                  allow_private_network=True, profile_dir=Path("data"), profile_origin=origins[0],
                  persist_keys=["locale"]),
             [str(explicit), "--allow-private-network", "--https-only",
              "--allow-origin", origins[0], "--allow-origin", origins[1],
              "--profile-dir", "data", "--profile-origin", origins[0],
              "--persist-key", "locale", "mcp"]),
            (dict(allow_origins=("https://one.example.org",)),
             ["dashdom", "--allow-origin", "https://one.example.org", "mcp"]),
        ]:
            with self.subTest(command=command), patch("dashdom.Popen", side_effect=FileNotFoundError) as spawn:
                with self.assertRaises(FileNotFoundError):
                    DashDOM(**options)
                spawn.assert_called_once_with(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                              shell=False)

    def test_invalid_launch_policy_never_starts_a_process(self):
        invalid = [[], (), "https://example.org", [None], ["https://example.org"] * 65]
        invalid.extend([value] for value in (
            "", "--allow-private-network", "ftp://example.org", "https://u@example.org",
            "https://*.example.org", "https://example.org:0", "https://example.org:",
            "https://example.org:99999", "https://example.org/.", "https://example.org?",
            "https://example.org#secret", "https://example.org\n", "https://" + "x" * 2048,
        ))
        with patch("dashdom.Popen") as spawn:
            for origins in invalid:
                with self.subTest(origins=origins), self.assertRaises(ValueError):
                    DashDOM(allow_origins=origins)
            for options in (dict(https_only="false"), dict(allow_private_network=1),
                            dict(_child=object(), https_only=True)):
                with self.assertRaises(ValueError):
                    DashDOM(**options)
            spawn.assert_not_called()

    def test_python_and_node_round_trip(self):
        with tempfile.TemporaryDirectory(dir=HERE) as tmp, chdir(tmp):
            Path("mcp").write_text(SERVER, encoding="utf-8")
            with DashDOM(sys.executable) as browser:
                a, b = browser.tab("research"), browser.tab("two")
                result = a.read("https://example.test/book?token=secret-query#secret-fragment",
                                language="es", javascript=False, idle_ms=50)
                self.assertEqual(result["args"]["view"], "overview")
                self.assertEqual(result["args"]["idle_ms"], 50)
                b.read("https://example.test/other")
                self.assertEqual(a.wait("h1")["args"]["selector"], "h1")
                self.assertEqual(a.click("button", "Go")["args"]["target"]["name"], "Go")
                self.assertEqual(b.call("dashdom_snapshot")["url"], "https://example.test/other")
                with self.assertRaises(ValueError):
                    a.call("dashdom_snapshot", session_id="two")
                with self.assertRaises(DashDOMError) as exc:
                    a.call("dashdom_invalid")
                self.assertEqual(exc.exception.diagnostic["code"], "test")
                b.close()
                browser.save_profile("python.json")
                with self.assertRaises(FileExistsError):
                    browser.save_profile("python.json")
            self.assertEqual(json.loads(Path("python.json").read_bytes()), {
                "version": 1, "tabs": [{"name": "research", "url": "https://example.test/book",
                                        "language": "es", "javascript": False}]
            })
            subprocess.run(["node", str(HERE / "test_clients.mjs"), sys.executable],
                           check=True, timeout=30)
            with DashDOM(sys.executable) as browser:
                restored = browser.restore_profile("node.json")
                self.assertEqual(restored["research"]["args"]["language"], "es")
                self.assertEqual(restored["two"]["url"], "https://example.test/news")
                with self.assertRaises(ValueError):
                    browser.restore_profile("bad.json")


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        # Deliver both discovery replies, then keep stdout open until the
        # worker sees EOF or is killed. Tool calls never get a reply.
        self.eof = eof = Event()

        class Replies(BytesIO):
            def __iter__(self):
                yield from self.readlines()
                eof.wait(10)

        results = [{"protocolVersion": "2025-11-25"},
                   {"tools": [{"name": "dashdom_navigate", "inputSchema": {"properties": {}}}]}]
        lines = b"".join((json.dumps(dict(id=i, jsonrpc="2.0", result=r)) + "\n").encode()
                         for i, r in enumerate(results, 1))
        self.child = Mock(stdout=Replies(lines))
        self.child.stdin.close.side_effect = eof.set
        self.browser = self.enterContext(DashDOM(_child=self.child))
        self.child.stdin.write.reset_mock()
        self.tab = self.browser.tab()

    def check_terminal(self, writes=1):
        self.browser.close()
        with self.assertRaises(DashDOMError) as exc:
            self.tab.call("dashdom_snapshot")
        self.assertEqual(exc.exception.diagnostic["code"], "transport_closed")
        self.assertEqual(self.child.stdin.write.call_count, writes)
        self.child.stdin.close.assert_called_once()
        self.assertFalse(self.browser._writer.is_alive())
        self.assertFalse(self.browser._thread.is_alive())
        self.assertTrue(self.child.stdout.closed)

    def test_close_wakes_pending_and_queued_calls_before_reaping(self):
        entered, reaping, release = Event(), Event(), Event()
        receive = self.browser._messages.get

        def pending(timeout):
            entered.set()
            return receive(timeout=timeout)

        def wait(timeout):
            reaping.set()
            self.assertTrue(release.wait(5))
            self.eof.set()

        self.child.wait.side_effect = wait
        self.child.stdin.close.side_effect = None
        # Keep the listener alive so only close(), not EOF, can wake the caller.
        with patch.object(self.browser._messages, "get", pending), ThreadPoolExecutor(3) as pool:
            first = pool.submit(self.tab.wait, "#never")
            try:
                self.assertTrue(entered.wait(5))
                second = pool.submit(self.tab.call, "dashdom_snapshot")
                closed = pool.submit(self.browser.close)
                self.assertTrue(reaping.wait(5))
                for future in (first, second):
                    with self.assertRaises(DashDOMError) as exc:
                        future.result(5)
                    self.assertEqual(exc.exception.diagnostic["code"], "transport_closed")
            finally:
                release.set()
            closed.result(5)
        self.check_terminal()
        self.child.wait.assert_called_once_with(timeout=3)
        self.child.kill.assert_not_called()

    def block_write(self):
        writing, killed = Event(), Event()

        def write(_):
            with self.browser._writing:
                writing.set()
                self.browser._writing.notify_all()
            if not killed.wait(5):
                raise AssertionError("Blocked writer was never interrupted")
            raise BrokenPipeError

        self.child.stdin.write.side_effect = write
        self.child.wait.side_effect = [subprocess.TimeoutExpired("dashdom", 3), 1]
        self.child.kill.side_effect = killed.set
        return writing

    def test_blocked_write_cannot_prevent_shutdown(self):
        writing = self.block_write()
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(self.tab.click, "button", "Save")
            self.assertTrue(writing.wait(5))
            self.browser.close()
            with self.assertRaises(DashDOMError) as exc:
                first.result(5)
            self.assertEqual(exc.exception.diagnostic["code"], "transport_closed")
        self.child.kill.assert_called_once()
        self.assertEqual(self.child.wait.call_args_list, [call(timeout=3), call(timeout=3)])
        self.check_terminal()

    def test_blocked_write_timeout_is_terminal_and_never_replayed(self):
        writing = self.block_write()
        wait = self.browser._writing.wait_for

        def expire(predicate, timeout=None):
            if timeout is None:  # The writer waiting for work.
                return wait(predicate)
            self.assertTrue(wait(writing.is_set, timeout=5))
            return False  # Expire the sender immediately once its write is blocked.

        with patch.object(self.browser._writing, "wait_for", expire), self.assertRaises(TimeoutError) as exc:
            self.tab.click("button", "Save")
        self.assertEqual(exc.exception.diagnostic["code"], "transport_timeout")
        self.child.kill.assert_called_once()
        self.check_terminal()

    def test_write_and_reply_share_one_deadline(self):
        with patch("dashdom.monotonic", side_effect=[100, 110, 115, 120, 130]), \
                patch.object(self.browser._messages, "get", side_effect=Empty) as receive:
            with self.assertRaises(TimeoutError) as exc:
                self.tab.click("button", "Save")
        self.assertEqual(exc.exception.diagnostic["code"], "transport_timeout")
        receive.assert_called_once_with(timeout=40)
        self.check_terminal()

    def test_deadline_expires_before_writer_claims_request(self):
        # Start at 100, enqueue at 110, schedule the writer at the deadline.
        with patch("dashdom.monotonic", side_effect=[100, 110, 170, 171]):
            with self.assertRaises(TimeoutError) as exc:
                self.tab.click("button", "Save")
        self.assertEqual(exc.exception.diagnostic["code"], "transport_timeout")
        self.check_terminal(writes=0)

    def test_reply_delivered_after_deadline_is_not_a_success(self):
        late = json.dumps({"jsonrpc": "2.0", "id": 3, "result": {"structuredContent": {"ok": True}}})
        with patch("dashdom.monotonic", side_effect=[100, 110, 115, 120, 130, 171]), \
                patch.object(self.browser._messages, "get", return_value=late) as receive:
            with self.assertRaises(TimeoutError) as exc:
                self.tab.click("button", "Save")
        self.assertEqual(exc.exception.diagnostic["code"], "transport_timeout")
        receive.assert_called_once_with(timeout=40)
        self.check_terminal()

    def test_failed_cleanup_preserves_timeout_in_context_manager(self):
        self.child.wait.side_effect = subprocess.TimeoutExpired("private arguments", 3)
        with patch.object(self.browser._messages, "get", side_effect=Empty):
            with self.assertRaises(TimeoutError) as exc, self.browser:
                self.tab.click("button", "Save")
        self.assertEqual(exc.exception.diagnostic["code"], "transport_timeout")
        self.assertEqual(exc.exception.__notes__, ["DashDOM worker cleanup also failed."])
        self.child.kill.assert_called_once()
        self.check_terminal()

    def test_failed_cleanup_preserves_eof_diagnostic(self):
        self.child.wait.side_effect = subprocess.TimeoutExpired("private arguments", 3)
        self.eof.set()
        with self.assertRaisesRegex(DashDOMError, "exited before replying") as exc:
            self.tab.call("dashdom_snapshot")
        self.assertIsNone(exc.exception.diagnostic)
        self.assertEqual(exc.exception.__notes__, ["DashDOM worker cleanup also failed."])
        self.check_terminal()

    def test_pipe_failure_is_terminal(self):
        self.child.stdin.write.side_effect = BrokenPipeError
        with self.assertRaises(DashDOMError) as exc:
            self.tab.click("button", "Save")
        self.assertEqual(exc.exception.diagnostic["code"], "transport_error")
        self.check_terminal()

    def test_unresponsive_process_has_a_bounded_post_kill_wait(self):
        self.child.wait.side_effect = subprocess.TimeoutExpired("dashdom", 3)
        with self.assertRaises(DashDOMError) as exc:
            self.browser.close()
        self.assertEqual(exc.exception.diagnostic["code"], "transport_error")
        self.child.kill.assert_called_once()
        self.assertEqual(self.child.wait.call_args_list, [call(timeout=3), call(timeout=3)])
        with self.assertRaises(DashDOMError):
            self.tab.call("dashdom_snapshot")
        self.child.stdin.write.assert_not_called()


class StepTests(unittest.TestCase):
    def browser(self, click_fields=None):
        tools = [{"name": "dashdom_navigate", "inputSchema": {"properties": {}}}]
        if click_fields is not None:
            tools.append({"name": "dashdom_click", "inputSchema": {"properties": click_fields}})
        replies = [{"protocolVersion": "2025-11-25"}, {"tools": tools}]
        lines = b"".join((json.dumps(dict(id=i, jsonrpc="2.0", result=r)) + "\n").encode()
                         for i, r in enumerate(replies, 1))
        client = self.enterContext(DashDOM(_child=Mock(stdout=BytesIO(lines))))
        client._request = Mock(return_value={"structuredContent": {}})
        return client

    def setUp(self):
        self.client = self.browser({"revision": {"type": ["integer", "null"]}})
        self.tab = self.client.tab("one")
        self.stale = {"isError": True, "structuredContent": {"error": "changed",
                      "diagnostic": {"code": "stale_reference"}}}

    def test_text_revision_restart_keeps_query_and_limit(self):
        page = {"revision": 9, "offset": 0, "text": "東京 57"}
        args = dict(query="東京   57", limit=5, session_id="one")
        self.client._request.side_effect = [self.stale, {"structuredContent": page}]
        result = self.tab.text_window(query="東京   57", limit=5, offset=20, revision=8)
        self.assertEqual(result, {"restarted": True, "page": page})
        self.assertEqual(self.client._request.call_args_list, [
            call("tools/call", name="dashdom_text", arguments=dict(args, offset=20, revision=8)),
            call("tools/call", name="dashdom_text", arguments=dict(args, offset=0)),
        ])

    def test_text_uses_only_the_structured_code_and_restarts_at_most_once(self):
        for revision, reply, count in [
            (None, self.stale, 1), (8, self.stale, 2),
            (8, {"isError": True, "structuredContent": {"error": "stale_reference"}}, 1),
            (8, {"isError": True, "structuredContent": {"diagnostic": {"code": "limit"}}}, 1),
            (8, DashDOMError("stale_reference", "stale_reference"), 1),
            (8, TimeoutError(), 1),
        ]:
            self.client._request = Mock(side_effect=[reply, reply])
            with self.subTest(reply=reply), self.assertRaises((DashDOMError, TimeoutError)):
                self.tab.text_window(revision=revision)
            self.assertEqual(self.client._request.call_count, count)

    def test_unexpected_pinned_text_revision_fails_without_retry(self):
        for page in ({}, {"revision": 2}, {"revision": True}):
            self.client._request = Mock(return_value={"structuredContent": page})
            with self.assertRaises(DashDOMError) as exc:
                self.tab.text_window(revision=1)
            self.assertEqual(exc.exception.diagnostic["code"], "revision_mismatch")
            self.client._request.assert_called_once()

    def test_validation_precedes_click_reservation_and_text_dispatch(self):
        for options in (dict(limit=0), dict(limit=4001), dict(query=" "), dict(query=1),
                        dict(query="日" * 342), dict(query="two", limit=2), dict(offset=1),
                        dict(offset=-1), dict(offset=True), dict(offset=2**53, revision=1),
                        dict(revision=False), dict(revision=0), dict(revision=2**53)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.tab.text_window(**options)
        valid = dict(action_id="save_1.2-3", role="button", name="Save", revision=1)
        for changes in (dict(action_id=""), dict(action_id="a\n"), dict(action_id="x" * 129),
                        dict(action_id=1), dict(role="bad"), dict(name=" "), dict(name="日" * 342),
                        dict(revision=0), dict(revision=True), dict(revision=2**53), dict(view="bad")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.tab.click_once(**{**valid, **changes})
        self.client._request.assert_not_called()
        self.tab.click_once(**valid)
        self.client._request.assert_called_once_with("tools/call", name="dashdom_click",
            arguments=dict(target=dict(role="button", name="Save"), revision=1, view="overview", session_id="one"))

    def test_unadvertised_click_revision_fails_before_reservation(self):
        for fields in (None, {}, {"revision": None}):
            browser = self.browser(fields)
            with self.assertRaises(DashDOMError) as exc:
                browser.tab().click_once("save", "button", "Save", revision=1)
            self.assertEqual(exc.exception.diagnostic["code"], "unsupported_revision")
            self.assertFalse(browser._click_ids)
            browser._request.assert_not_called()

    def test_duplicate_in_flight_and_after_lost_reply(self):
        entered, release = Event(), Event()

        def uncertain(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(timeout=5))
            raise TimeoutError("No reply")

        self.client._request.side_effect = uncertain
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.tab.click_once, "save", "button", "Save", revision=1)
            try:
                self.assertTrue(entered.wait(timeout=5))
                with self.assertRaises(DashDOMError) as exc:
                    self.client.tab("two").click_once("save", "button", "Other", revision=2)
                self.assertEqual(exc.exception.diagnostic["code"], "duplicate_action")
                self.assertFalse(first.done())
            finally:
                release.set()
            with self.assertRaises(TimeoutError):
                first.result(timeout=5)
        with self.assertRaises(DashDOMError) as exc:
            self.tab.click_once("save", "button", "Save", revision=1)
        self.assertEqual(exc.exception.diagnostic["code"], "duplicate_action")
        self.client._request.assert_called_once()

    def test_click_limit_never_evicts_an_old_id(self):
        for index in range(1024):
            self.tab.click_once(str(index), "button", "Save", revision=1)
        for key, code in (("1024", "action_limit"), ("0", "duplicate_action")):
            with self.assertRaises(DashDOMError) as exc:
                self.client.tab("two").click_once(key, "button", "Save", revision=2)
            self.assertEqual(exc.exception.diagnostic,
                             {"code": code, "stage": "interaction", "hint": str(exc.exception)})
        self.assertEqual(self.client._request.call_count, 1024)
        self.browser({"revision": {}}).tab().click_once("0", "button", "Save", revision=1)


class ReaderTests(unittest.TestCase):
    url = "https://example.org/schedule"
    schema = {"type": "object", "additionalProperties": False, "required": ["url"],
              "properties": {k: {} for k in "url format selector query language index offset limit".split()}}
    tool = {"name": "dashdom_read", "inputSchema": schema,
            "annotations": {"readOnlyHint": True, "destructiveHint": False}}

    def child(self, catalog=None, reply=None):
        results = [{"protocolVersion": "2025-11-25", "serverInfo": {"name": "dashdom-reader"}},
                   {"tools": [self.tool]} if catalog is None else catalog]
        if reply is not None:
            results.append(reply)
        lines = b"".join((json.dumps(dict(id=i, jsonrpc="2.0", result=r)) + "\n").encode()
                         for i, r in enumerate(results, 1))
        return Mock(stdout=BytesIO(lines))

    def requests(self, child):
        child.stdin.close.assert_called_once()
        child.wait.assert_called_once_with(timeout=3)
        self.assertTrue(child.stdout.closed)
        return [json.loads(c.args[0]) for c in child.stdin.write.call_args_list]

    def test_reader_launch_and_fields(self):
        origin = "HTTPS://example.org:443/"
        policy = dict(binary=Path("trusted reader"), https_only=True, allow_private_network=True,
                      allow_origins=[origin])
        for launch, fields, command in [
            ({}, {}, ["dashdom"]),
            (policy, dict(format="table", language="fr", index=0, offset=3, limit=5),
             ["trusted reader", "--allow-private-network", "--https-only", "--allow-origin", origin]),
            ({}, dict(selector="h2", query="--allow-private-network"), ["dashdom"]),
        ]:
            child = self.child(reply={"structuredContent": {"title": "Times"}})
            with self.subTest(fields=fields), patch("dashdom.Popen", return_value=child) as spawn:
                self.assertEqual(read_page(self.url, **launch, **fields), {"title": "Times"})
                spawn.assert_called_once_with(command + ["mcp", "--access", "reader"],
                                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, shell=False)
                requests = self.requests(child)
                self.assertEqual([r["method"] for r in requests], [
                    "initialize", "notifications/initialized", "tools/list", "tools/call"])
                self.assertEqual(requests[-1]["params"], {"name": "dashdom_read",
                    "arguments": {"url": self.url, "format": "page", "offset": 0, **fields}})

    def test_invalid_reader_fields_do_not_launch(self):
        with patch("dashdom.Popen") as spawn:
            for options in (dict(javascript=True), dict(session_id="other"), dict(profile_dir="data"),
                            dict(access="browser"), dict(_child=object()), dict(action="click")):
                with self.subTest(options=options), self.assertRaises(TypeError):
                    read_page(self.url, **options)
            for options in (dict(allow_origins=[]), dict(allow_private_network="false"), dict(https_only=1),
                            dict(format="table", query="item"), dict(format="article", selector="h1"),
                            dict(index=0), dict(format="table", index=-1), dict(format="article", limit=21),
                            dict(offset=2**53), dict(limit=True), dict(offset=None), dict(language="fr\n"),
                            dict(selector="日" * 342), dict(query="long", limit=3)):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    read_page(self.url, **options)
            spawn.assert_not_called()

    def test_tool_drift_before_sending_url(self):
        other = {"name": "dashdom_navigate"}
        extra = dict(self.schema, properties=dict(self.schema["properties"], javascript={}))
        for catalog in ({"tools": []}, {"tools": [other]}, {"tools": [self.tool, other]},
                        {"tools": [self.tool], "nextCursor": "more"},
                        {"tools": [dict(self.tool, inputSchema=extra)]},
                        {"tools": [dict(self.tool, annotations={"readOnlyHint": False})]}):
            child = self.child(catalog=catalog)
            with self.subTest(catalog=catalog), patch("dashdom.Popen", return_value=child):
                with self.assertRaises(DashDOMError):
                    read_page(self.url)
                self.assertEqual([r["method"] for r in self.requests(child)],
                                 ["initialize", "notifications/initialized", "tools/list"])

    def test_reader_error_and_eof_cleanup(self):
        diagnostic = {"code": "limit", "stage": "request"}
        error = {"isError": True, "structuredContent": {"error": "too large", "diagnostic": diagnostic}}
        for reply in (error, {}, None):
            child = self.child(reply=reply)
            with self.subTest(reply=reply), patch("dashdom.Popen", return_value=child):
                with self.assertRaises(DashDOMError) as exc:
                    read_page(self.url)
                self.assertEqual(exc.exception.diagnostic, diagnostic if reply is error else None)
                self.assertEqual(len(self.requests(child)), 4)

    def test_failed_initialization_reaps_unresponsive_reader(self):
        child = Mock(stdout=BytesIO())
        child.wait.side_effect = [subprocess.TimeoutExpired("dashdom", 3), 0]
        with patch("dashdom.Popen", return_value=child), self.assertRaises(DashDOMError):
            read_page(self.url)
        child.stdin.close.assert_called_once()
        child.kill.assert_called_once()
        self.assertEqual(child.wait.call_count, 2)
        self.assertTrue(child.stdout.closed)


BINARY = None


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Cookie")))
        page = b"""<title>Timetable</title><h1>Timetable</h1>
            <input aria-label="Passenger"><button>Choose</button><p id="status">loading</p>
            <script>
            const status = document.getElementById("status");
            setTimeout(() => status.textContent = localStorage.getItem("passenger") || "ready", 20);
            document.querySelector("button").onclick = () => {
                localStorage.setItem("passenger", document.querySelector("input").value);
                document.cookie = "user=private-cookie";
                status.textContent = "chosen";
            };
            </script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)


class LiveClients(unittest.TestCase):
    def test_click_once_and_text_recovery(self):
        if BINARY is None:
            self.skipTest("Supply a source-built DashDOM executable for live tests")

        class Order(Fixture):
            def do_GET(self):
                self.respond("Before")

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                self.respond("After")

            def respond(self, state):
                self.server.requests.append((self.command, self.path))
                page = (f'<title>Order</title><p>{state} saving</p>'
                        '<form action="/save" method="post"><button>Save</button></form>').encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

        with LoopbackServer(Order) as site:
            origin = f"http://127.0.0.1:{site.server_port}"
            site.requests = []
            thread = Thread(target=site.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                with DashDOM(BINARY, allow_private_network=True, allow_origins=[origin]) as browser:
                    tab = browser.tab()
                    revision = tab.read(origin + "/order")["revision"]
                    first = tab.text_window(limit=6)
                    self.assertFalse(first["restarted"])
                    self.assertEqual(first["page"]["text"], "Before")
                    offset = first["page"]["next_offset"]
                    continuation = tab.text_window(offset=offset, revision=revision)
                    self.assertFalse(continuation["restarted"])
                    self.assertEqual(continuation["page"]["offset"], offset)

                    current = tab.click_once("order.save", "button", "Save", revision=revision)["revision"]
                    self.assertNotEqual(current, revision)
                    restart = tab.text_window(offset=offset, revision=revision, limit=5)
                    self.assertTrue(restart["restarted"])
                    page = restart["page"]
                    self.assertEqual((page["revision"], page["offset"], page["text"]), (current, 0, "After"))
                    with self.assertRaises(DashDOMError) as exc:
                        tab.click_once("expired", "button", "Save", revision=revision)
                    self.assertEqual(exc.exception.diagnostic["code"], "stale_reference")
                    for key in ("order.save", "expired"):
                        with self.assertRaises(DashDOMError) as exc:
                            browser.tab().click_once(key, "button", "Save", revision=current, view="text")
                        self.assertEqual(exc.exception.diagnostic["code"], "duplicate_action")
                    tab.close()
                    with self.assertRaises(DashDOMError) as exc:
                        browser.tab().click_once("order.save", "button", "Save", revision=current)
                    self.assertEqual(exc.exception.diagnostic["code"], "duplicate_action")
                self.assertEqual(site.requests, [("GET", "/order"), ("POST", "/save")])
            finally:
                site.shutdown()
                thread.join()

    def test_reader(self):
        if BINARY is None:
            self.skipTest("Supply a source-built DashDOM executable for live tests")

        class Static(Fixture):
            def do_GET(self):
                self.server.requests.append((self.path, self.headers.get("Cookie"),
                                             self.headers.get("Accept-Language")))
                page = b"""<title>Departures</title><h1>Static</h1>
                    <script>document.querySelector('h1').textContent='Changed';fetch('/script')</script>
                    <table><tr><th>Platform</th></tr><tr><td>North</td></tr></table>"""
                self.send_response(200)
                self.send_header("Set-Cookie", "visit=private; Path=/; HttpOnly")
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

        with LoopbackServer(Static) as site:
            site.requests = []
            origin = f"http://127.0.0.1:{site.server_port}"
            options = dict(binary=BINARY, allow_private_network=True, allow_origins=[origin])
            thread = Thread(target=site.serve_forever, daemon=True)
            thread.start()
            try:
                with self.assertRaises(DashDOMError):
                    read_page(origin + "/private", binary=BINARY)
                with self.assertRaises(DashDOMError) as exc:
                    read_page(origin + "/private?token=private-input", **options)
                self.assertEqual(exc.exception.diagnostic["code"], "url")
                self.assertNotIn("private-input", str(exc.exception))
                page = read_page(origin + "/a", selector="h1", language="fr", **options)
                self.assertEqual(page["matches"][0]["text"], "Static")
                self.assertNotIn("Changed", page["text"])
                self.assertFalse({"session_id", "revision", "controls"} & page.keys())
                table = read_page(origin + "/b", format="table", index=0, **options)
                self.assertEqual(table["format"], "table")
                self.assertEqual(table["columns"], ["Platform"])
                self.assertEqual(table["rows"], [["North"]])
                self.assertEqual(site.requests, [("/a", None, "fr"), ("/b", None, "en")])
            finally:
                site.shutdown()
                thread.join()

    def test_loopback(self):
        if BINARY is None:
            self.skipTest("Supply a source-built DashDOM executable for live tests")
        with tempfile.TemporaryDirectory(dir=HERE) as tmp, chdir(tmp), \
                LoopbackServer(Fixture) as site:
            site.requests = []
            origin = f"http://127.0.0.1:{site.server_port}"
            thread = Thread(target=site.serve_forever, daemon=True)
            thread.start()
            try:
                with DashDOM(BINARY, allow_private_network=True) as browser:
                    tab = browser.tab("one")
                    page = tab.read(origin + "/a?token=private-query#private-hash", idle_ms=100)
                    self.assertEqual(page["control_total"], 2)
                    self.assertIn("ready", tab.wait("#status", text="ready")["text"])
                    tab.call("dashdom_fill", target={"role": "textbox", "name": "Passenger"},
                             value="private-input")
                    self.assertIn("chosen", tab.click("button", "Choose")["text"])
                    browser.tab("two").read(origin + "/b", idle_ms=100)
                    self.assertIn("ready", browser.tab("two").wait("#status", text="ready")["text"])
                    flow = browser.tab("workflow")
                    result = flow.workflow(origin + "/flow", "h1", language="fr", javascript=False)
                    self.assertEqual(result["texts"], ["Timetable"])
                    self.assertEqual(flow.network()["events"], [])
                    with self.assertRaises(DashDOMError):
                        tab.read(origin.replace("://", "://user:private-password@"))
                    browser.save_profile("live-python.json")
                    self.assertNotIn("private-", Path("live-python.json").read_text())
                subprocess.run(["node", str(HERE / "test_clients.mjs"), str(BINARY), origin],
                               check=True, timeout=100)
                with DashDOM(BINARY, allow_private_network=True) as restored:
                    pages = restored.restore_profile("live-node.json")
                    self.assertEqual(pages["one"]["url"], origin + "/a")
                    self.assertEqual(pages["workflow"]["url"], origin + "/search")
                    entry = json.loads(Path("live-node.json").read_text())["tabs"][-1]
                    self.assertEqual((entry["language"], entry["javascript"]), ("ja", True))
                    self.assertIn("ready", restored.tab("one").wait("#status", text="ready")["text"])
                self.assertEqual(site.requests, [(path, None) for path in [
                    "/a?token=private-query", "/b", "/flow", "/a", "/b", "/flow",
                    "/b?token=private-node", "/search", "/a", "/b", "/search"
                ]])
            finally:
                site.shutdown()
                thread.join()


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        BINARY = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
