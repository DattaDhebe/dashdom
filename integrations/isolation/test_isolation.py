"""Exercise the isolation broker. Supply --image only on a Docker test host."""

import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from queue import Queue
import subprocess
import sys
from threading import Thread
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import serve
from isolated_worker import container_args
from dashdom import DashDOM, DashDOMError

DASHDOM = None
IMAGE = None


def call(broker, tab="default", tool="dashdom_snapshot", **args):
    return broker.dispatch("tools/call", dict(name=tool, arguments=dict(session_id=tab, **args)))


def initialize(factory, capacity=2):
    broker = serve.Broker(factory, capacity)
    broker.dispatch("initialize", {"protocolVersion": "2025-11-25"})
    return broker


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.first, self.second = Mock(), Mock()
        for worker in (self.first, self.second):
            worker.tools = [{"name": "dashdom_" + name} for name in ("snapshot", "close_session")]
            worker.server_info = {"protocolVersion": "2025-11-25"}
        self.spawn = Mock(side_effect=[self.first, self.second])
        self.broker = initialize(self.spawn, capacity=1)
        self.addCleanup(self.broker.close)

    def test_reject_invalid_calls_and_ignore_notifications(self):
        for tab in (None, 0, "a/b", "", "x" * 129):
            with self.subTest(tab=tab), self.assertRaises(serve.RpcError):
                call(self.broker, tab)
        with self.assertRaises(serve.RpcError):
            call(self.broker, "a", "unknown")
        self.assertIsNone(serve.answer(self.broker, b'{"jsonrpc":"2.0","method":"tools/call",'
                                                  b'"params":{"name":"dashdom_snapshot"}}'))
        self.first.call.assert_not_called()
        self.assertFalse(self.broker.tabs)

    def test_bounded_frame_recovery_and_eof_cleanup(self):
        call(self.broker)
        ping = b'{"jsonrpc":"2.0","id":"abc","method":"ping"}\n'
        source = BytesIO(b"{" + b"x" * (serve.MAX_REQUEST * 2) + ping + b"\xff\n" + ping)
        sink = BytesIO()
        serve.serve(self.broker, source, sink)
        replies = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([r["error"]["code"] for r in replies[:-1]], [-32700, -32700])
        self.assertEqual(replies[-1], dict(jsonrpc="2.0", id="abc", result={}))
        self.first.close.assert_called_once()

    def test_worker_reply_limit_kills_before_forwarding(self):
        worker = Mock(_messages=Queue())
        worker._proc.stdout = BytesIO(b"x" * 100 + b"\n")
        with patch.object(serve, "MAX_REPLY", 32):
            serve.Browser._listen(worker)
        worker._proc.kill.assert_called_once()
        self.assertIsNone(worker._messages.get_nowait())

    def test_transport_failure_never_retries_or_reuses_worker(self):
        self.first.call.side_effect = TimeoutError("private URL")
        failure = call(self.broker)
        self.assertTrue(failure["isError"])
        self.assertNotIn("private URL", str(failure))
        self.first.call.assert_called_once()
        self.first.close.assert_called_once()
        self.spawn.assert_called_once()
        call(self.broker)
        self.second.call.assert_called_once()

    def test_capacity_close_and_reopen(self):
        call(self.broker, "a")
        self.assertTrue(call(self.broker, "b")["isError"])
        call(self.broker, "absent", "dashdom_close_session")
        self.spawn.assert_called_once()
        self.first.close.assert_not_called()
        call(self.broker, "a", "dashdom_close_session")
        self.first.close.assert_called_once()
        call(self.broker, "a")
        self.second.call.assert_called_once()

    def test_docker_flags_offline_by_default(self):
        argv = container_args("local:trusted", "test", 3, False)
        for opt in ["--pull=never", "--rm", "--read-only", "65532:65532", "--ipc=none",
                    "no-new-privileges", "--cap-drop=ALL", "--memory=768m", "--memory-swap=768m",
                    "--cpus=1", "--pids-limit=64", "nofile=256:256", "core=0:0", "DASHDOM_WORKER_SLOT=3"]:
            self.assertIn(opt, argv)
        self.assertEqual(argv[argv.index("--network") + 1], "none")
        self.assertIn("bridge", container_args("local:trusted", "test", 1, True))
        with self.assertRaises(ValueError):
            container_args("--privileged", "test", 1, False)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        cookie = self.headers.get("Cookie", "empty")
        body = f"<title>{cookie}</title><button>Submit</button>".encode()
        self.send_response(200)
        if self.path == "/set":
            self.send_header("Set-Cookie", "marker=one; Path=/")
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def site():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}"
        finally:
            http.shutdown()
            thread.join()


class NativeTests(unittest.TestCase):
    def setUp(self):
        if not DASHDOM:
            self.skipTest("supply --dashdom to exercise local workers")

    def test_stdio_tabs_do_not_share_cookies_or_references(self):
        cmd = [sys.executable, "-B", str(Path(serve.__file__)), "--dashdom", DASHDOM,
               "--allow-private-network", "--max-tabs", "2"]
        with site() as url, subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            with DashDOM(_child=child) as client:
                a, b = client.tab("a"), client.tab("b")
                left = a.call("dashdom_navigate", url=url + "/set")
                right = b.call("dashdom_navigate", url=url + "/read")
                self.assertEqual(right["title"], "empty")
                ref = left["elements"][0]["reference"]
                self.assertNotEqual(ref, right["elements"][0]["reference"])
                self.assertNotEqual(left["revision"], right["revision"])
                with self.assertRaises(DashDOMError):
                    b.call("dashdom_click", element_ref=ref)
                with self.assertRaisesRegex(DashDOMError, "limit"):
                    client.tab("third").read(url + "/read")
                a.call("dashdom_close_page")
                self.assertEqual(a.read(url + "/read")["title"], "marker=one")
                a.close()
                fresh = a.call("dashdom_navigate", url=url + "/read")
                self.assertEqual(fresh["title"], "empty")
                self.assertNotEqual(fresh["elements"][0]["reference"], ref)
                with self.assertRaises(DashDOMError):
                    a.call("dashdom_click", element_ref=ref)
                self.assertEqual(b.call("dashdom_snapshot")["revision"], right["revision"])
            self.assertEqual(child.returncode, 0)

    def test_dead_worker_is_discarded_without_disturbing_its_peer(self):
        broker = initialize(lambda: serve.Browser(DASHDOM, allow_private_network=True))
        self.addCleanup(broker.close)
        with site() as url:
            def load(tab):
                return call(broker, tab, "dashdom_navigate", url=url + "/read")["structuredContent"]

            first, peer = load("one"), load("two")
            worker = broker.tabs["one"]
            self.assertNotEqual(worker._proc.pid, broker.tabs["two"]._proc.pid)
            worker._proc.kill()
            worker._proc.wait(timeout=5)
            self.assertTrue(call(broker, "one")["isError"])
            self.assertNotIn("one", broker.tabs)
            self.assertFalse(Path(worker.folder.name).exists())
            self.assertEqual(call(broker, "two")["structuredContent"]["revision"], peer["revision"])
            self.assertNotEqual(load("one")["elements"][0]["reference"], first["elements"][0]["reference"])

    def test_worker_timeout_stops_only_the_affected_tab(self):
        broker = initialize(lambda: serve.Browser(DASHDOM, allow_private_network=True))
        self.addCleanup(broker.close)
        with site() as url:
            call(broker, "one", "dashdom_navigate", url=url + "/read")
            peer = call(broker, "two", "dashdom_navigate", url=url + "/read")["structuredContent"]
            worker = broker.tabs["one"]
            with patch.object(serve, "DEADLINE", 0.2):
                result = call(broker, "one", "dashdom_wait", selector="#never", timeout_ms=10000)
            self.assertTrue(result["isError"])
            self.assertNotIn("one", broker.tabs)
            self.assertIsNotNone(worker._proc.poll())
            self.assertEqual(call(broker, "two")["structuredContent"]["revision"], peer["revision"])


class DockerTests(unittest.TestCase):
    def test_local_image_workers(self):
        if not IMAGE:
            self.skipTest("supply --image to exercise a trusted local Docker image")
        broker = initialize(lambda: serve.Browser(None, image=IMAGE))
        self.addCleanup(broker.close)
        names = set()
        for tab in ("a", "b"):
            result = call(broker, tab)
            self.assertEqual(result["structuredContent"]["diagnostic"]["code"], "no_page")
            name = broker.tabs[tab].container
            names.add(name)
            data = json.loads(subprocess.check_output(["docker", "inspect", name], timeout=10))[0]
            self.assertEqual(data["Config"]["User"], "65532:65532")
            host = data["HostConfig"]
            self.assertTrue(host["ReadonlyRootfs"])
            self.assertEqual(host["NetworkMode"], "none")
            self.assertEqual(host["PidsLimit"], 64)
            self.assertEqual(host["NanoCpus"], 1_000_000_000)
            self.assertEqual(host["Memory"], 768 * 1024 * 1024)
            self.assertFalse(data["Mounts"])
        self.assertEqual(len(names), 2)
        broker.close()
        for name in names:
            self.assertEqual(subprocess.check_output(
                ["docker", "ps", "-aq", "--filter", f"name=^/{name}$"], timeout=10), b"")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom")
    parser.add_argument("--image")
    options, rest = parser.parse_known_args()
    DASHDOM, IMAGE = options.dashdom, options.image
    unittest.main(argv=[sys.argv[0], *rest], verbosity=2)
