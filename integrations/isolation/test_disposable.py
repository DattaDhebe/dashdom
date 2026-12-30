"""Offline disposable-mode tests and an opt-in native loopback regression."""

import argparse
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import serve
from fixture_http import LoopbackServer
from permissions import ToolPolicy


BINARY = None
NAVIGATE = "dashdom_navigate"
WORKFLOW = "dashdom_workflow"
URL = "https://fixture.invalid/"


class Worker:
    def __init__(self, static=False):
        self.isolated_reads = static
        self.server_info = {"protocolVersion": "2025-06-18"}
        self.tools = [{"name": name, "inputSchema": {}} for name in ("dashdom_click", "dashdom_future")]
        for name, extra in [(NAVIGATE, ["view", "idle_ms"]),
                            (WORKFLOW, ["selector", "limit", "fields", "submit", "wait_selector", "wait_text"])]:
            props = {key: {} for key in ["url", "language", "javascript", "session_id", *extra]}
            self.tools.append({"name": name, "description": "Persistent tab",
                               "inputSchema": {"type": "object", "properties": props, "required": ["url"]}})
        self.call = Mock(return_value=serve.tool_result({"title": "loaded"}))
        self.close = Mock()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def call(broker, name, **args):
    return broker.dispatch("tools/call", {"name": name, "arguments": args})


class DisposableTests(unittest.TestCase):
    def broker(self, *workers, policy=None):
        self.spawn = Mock(side_effect=workers)
        broker = serve.Broker(self.spawn, 1, disposable=True, policy=policy)
        self.addCleanup(broker.close)
        broker.dispatch("initialize", {})
        return broker

    def test_discovery_preserves_native_options_without_retaining_a_tab(self):
        discovery = Worker()
        broker = self.broker(discovery)
        discovery.close.assert_called_once()
        self.assertIsNone(broker.spare)
        tools = broker.dispatch("tools/list", {})["tools"]
        self.assertEqual({t["name"] for t in tools}, {NAVIGATE, WORKFLOW})
        for entry in tools:
            native = next(t for t in discovery.tools if t["name"] == entry["name"])
            self.assertEqual(native["inputSchema"]["properties"]["session_id"], {})
            props = entry["inputSchema"]["properties"]
            self.assertEqual(props.keys(), native["inputSchema"]["properties"].keys())
            self.assertNotIn("enum", props["javascript"])
            self.assertIn("No session state", props["session_id"]["description"])
            self.assertIn("fresh worker", entry["description"])
            self.assertNotIn("Persistent tab", entry["description"])

    def test_repeated_label_is_discarded_and_actions_are_forwarded_once(self):
        first, second = Worker(), Worker()
        broker = self.broker(Worker(), first, second)
        load = dict(url=URL, javascript=False, view="full", idle_ms=80)
        action = dict(url=URL, javascript=True, fields=[{"name": "City", "value": "Kyoto"}],
                      submit="Search", selector="p", wait_selector="p", wait_text="found")
        for worker, name, args in [(first, NAVIGATE, load), (second, WORKFLOW, action)]:
            result = call(broker, name, session_id="same", **args)
            self.assertEqual(result, worker.call.return_value)
            worker.call.assert_called_once_with(name, args)
            worker.close.assert_called_once()
            self.assertFalse(broker.tabs)
        self.assertEqual(self.spawn.call_count, 3)

    def test_mode_policy_and_labels_are_checked_before_creating_any_call_worker(self):
        broker = self.broker(Worker(), policy=ToolPolicy(WORKFLOW))
        self.assertEqual([t["name"] for t in broker.dispatch("tools/list", {})["tools"]], [WORKFLOW])
        for name in (NAVIGATE, "dashdom_close_session", "dashdom_click", "dashdom_future"):
            with self.subTest(name=name), self.assertRaises(serve.RpcError):
                call(broker, name, url=URL)
        with self.assertRaises(serve.RpcError):
            call(broker, WORKFLOW, session_id="bad label")
        self.spawn.assert_called_once()
        discovery = Worker()
        with self.assertRaises(serve.RpcError):
            self.broker(discovery, policy=ToolPolicy("dashdom_click"))
        discovery.close.assert_called_once()

    def test_incompatible_or_changed_worker_closes_before_receiving_arguments(self):
        missing, changed, duplicate = Worker(), Worker(), Worker()
        missing.tools.pop()
        changed.tools[-1]["inputSchema"]["properties"]["submit"] = {"type": "number"}
        duplicate.tools.append(duplicate.tools[-1])
        workers = [missing, changed, duplicate, Worker(static=True)]
        broker = self.broker(Worker(), *workers)
        for worker in workers:
            self.assertTrue(call(broker, WORKFLOW, url=URL, selector="p")["isError"])
            worker.call.assert_not_called()
            worker.close.assert_called_once()

    def test_errors_close_the_worker_and_never_replay_a_submission(self):
        failed, invalid, rejected = Worker(), Worker(), Worker()
        failed.call.side_effect = TimeoutError("private detail")
        invalid.call.side_effect = serve.RpcError(-32602, "Invalid arguments")
        rejected.call.return_value = serve.tool_result({"error": "No match"}, True)
        broker = self.broker(Worker(), failed, invalid, rejected)
        args = dict(url=URL, selector="p", submit="Send")
        result = call(broker, WORKFLOW, **args)
        self.assertTrue(result["isError"])
        self.assertIn("outcome unknown", result["structuredContent"]["error"])
        self.assertNotIn("private detail", str(result))
        with self.assertRaises(serve.RpcError):
            call(broker, WORKFLOW, **args)
        self.assertEqual(call(broker, WORKFLOW, **args), rejected.call.return_value)
        for worker in (failed, invalid, rejected):
            worker.call.assert_called_once_with(WORKFLOW, args)
            worker.close.assert_called_once()
        self.assertEqual(self.spawn.call_count, 4)

    def test_static_mode_remains_separate_and_disables_scripts(self):
        worker = Worker(static=True)
        factory = Mock(side_effect=[Worker(static=True), worker])
        with self.assertRaises(ValueError):
            serve.Broker(factory, 1, disposable=True, isolated_reads=True)
        broker = serve.Broker(factory, 1, isolated_reads=True)
        self.addCleanup(broker.close)
        broker.dispatch("initialize", {})
        for disallowed in ({"javascript": True}, {"submit": "Search"}):
            with self.assertRaises(serve.RpcError):
                call(broker, WORKFLOW, url=URL, selector="p", **disallowed)
        factory.assert_called_once()
        call(broker, WORKFLOW, url=URL, selector="p")
        worker.call.assert_called_once_with(WORKFLOW, {"url": URL, "selector": "p", "javascript": False})
        worker.close.assert_called_once()

    def test_cli_exclusive_modes_and_native_budget_forwarding(self):
        with patch.object(sys, "argv", ["serve.py", "--disposable", "--isolated-reads"]), \
                redirect_stderr(StringIO()), self.assertRaises(SystemExit) as conflict:
            serve.main()
        self.assertEqual(conflict.exception.code, 2)
        args = ["serve.py", "--disposable", "--linux-sandbox", "--cpu-seconds", "5",
                "--memory-mib", "256", "--allow-tools", NAVIGATE]
        with patch.object(sys, "argv", args), patch.object(sys, "platform", "linux"), \
                patch.object(serve, "serve") as run, patch.object(serve, "Browser", return_value=Worker()) as create:
            serve.main()
            broker = run.call_args.args[0]
            self.assertTrue(broker.disposable)
            broker.dispatch("initialize", {})
            self.assertEqual([item["name"] for item in broker.tools], [NAVIGATE])
            options = create.call_args.kwargs
            self.assertTrue(options["linux_sandbox"])
            self.assertFalse(options["isolated_reads"])
            self.assertEqual((options["cpu_seconds"], options["memory_mib"]), (5, 256))
            create.return_value.close.assert_called_once()


class NativeDisposableTests(unittest.TestCase):
    def test_no_reused_cookies_storage_or_process_and_single_workflow_post(self):
        if BINARY is None:
            self.skipTest("supply --dashdom to run local native workers")
        from http.server import BaseHTTPRequestHandler
        from threading import Thread

        workers, cookies, posts = [], [], []

        def factory():
            worker = serve.Browser(BINARY, allow_private_network=True)
            workers.append(worker)
            return worker

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def respond(self, body):
                self.send_response(200)
                self.send_header("Set-Cookie", "marker=one; Path=/")
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                cookies.append(self.headers.get("Cookie"))
                self.respond(b"""<title>Server</title>
                    <form method="post" action="/save">
                      <input aria-label="City" name="city"><button>Save</button>
                    </form><script>
                    document.title = localStorage.getItem('state') || 'fresh';
                    localStorage.setItem('state', 'persisted');
                    </script>""")

            def do_POST(self):
                posts.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
                self.respond(b"<p id=result>Saved</p>")

        broker = serve.Broker(factory, 1, disposable=True)
        self.addCleanup(broker.close)
        with LoopbackServer(Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                broker.dispatch("initialize", {})
                args = dict(url=f"http://127.0.0.1:{server.server_port}/", session_id="same")
                for scripts, expected in [(True, "fresh"), (True, "fresh"), (False, "Server")]:
                    result = call(broker, NAVIGATE, **args, javascript=scripts)
                    self.assertEqual(result["structuredContent"]["title"], expected)
                    self.assertIsNotNone(workers[-1]._proc.poll())
                result = call(broker, WORKFLOW, **args, javascript=True, selector="#result",
                              fields=[dict(name="City", value="Kyoto")], submit="Save",
                              wait_selector="#result", wait_text="Saved")
                self.assertEqual(result["structuredContent"]["texts"], ["Saved"])
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(cookies, [None] * 4)
        self.assertEqual(posts, [("/save", b"city=Kyoto")])
        self.assertEqual(len(workers), 5)
        self.assertTrue(all(worker._proc.poll() is not None for worker in workers))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    params, extra = parser.parse_known_args()
    if params.dashdom:
        BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
