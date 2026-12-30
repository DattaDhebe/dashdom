"""Read pool checks. An explicit test fixture alone allows its own loopback origins."""

import argparse
from concurrent.futures import wait
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import read_pool as pool
from fixture_http import LoopbackServer


class StaticTests(unittest.TestCase):
    def test_canonical_origin_and_bad_inputs(self):
        self.assertEqual(pool._origin("HTTPS://Example.org:443/a?b=1"), "https://example.org")
        self.assertEqual(pool._origin("http://[2001:db8::10]:8080/"), "http://[2001:db8::10]:8080")
        for url in ["file:///a", "https://u:p@example.org", "https://@example.org",
                    "https://example.org:0", "http://127.1", "https://%65xample.org",
                    "https://example.org\\x", "https://example.org/\t", "https://example.org:"]:
            with self.assertRaises(ValueError):
                pool._origin(url)
        with pool.ReadPool(allowed_origins=["https://example.org/"]) as reader:
            with self.assertRaises(ValueError):
                reader.submit("http://example.org")
            with self.assertRaises(TypeError):
                reader.submit("https://example.org", javascript=True)
            with self.assertRaises(ValueError):
                reader.submit("https://example.org", limit=101)
            self.assertEqual(reader.stats().get("started", 0), 0)

    def test_limits_fail_closed_before_start(self):
        for options in (dict(workers=17), dict(capacity=1), dict(per_origin=3), dict(idle_seconds=0),
                        dict(max_reads=0), dict(allowed_origins=[]), dict(cpu_seconds=5),
                        dict(retire_mib=1), dict(memory_mib=256), dict(policy="unsupported"),
                        dict(javascript="false"), dict(javascript=1)):
            with self.assertRaises(ValueError), pool.ReadPool(**options):
                self.fail("Expected setup failure")

    def test_bad_reset_is_never_published_or_replayed(self):
        class Worker:
            reads = 0
            def __init__(self, *_, **kwargs):
                self.kwargs = kwargs

            def call(self, name, args):
                if name == "dashdom_navigate":
                    Worker.reads += 1
                    result = dict(url=args["url"], status=200, title="", text="private output")
                else:
                    result = dict(session_id="other", closed=True)
                return {"structuredContent": result}

            def close(self):
                pass

        with patch.object(pool, "Browser", Worker), pool.ReadPool(workers=1) as reader:
            for _ in range(2):
                with self.assertRaises(pool.ReadError) as error:
                    reader.submit("https://example.org/?q=private").result(5)
                self.assertNotIn("private", str(error.exception))
            self.assertEqual(Worker.reads, 2)
            self.assertEqual(reader.stats()["retired_error"], 2)

    def test_worker_auto_close_failure_reaches_pool_retirement(self):
        # Use the real SDK, worker and broker call path with an offline child.
        tools = [{"name": "dashdom_navigate", "inputSchema": {"properties": {}}}]
        results = [{"protocolVersion": "2025-11-25"}, {"tools": tools}]
        lines = b"".join((json.dumps(dict(id=i, jsonrpc="2.0", result=r)) + "\n").encode()
                         for i, r in enumerate(results, 1))
        child = Mock(stdout=BytesIO(lines))
        child.poll.return_value = None
        child.wait.side_effect = subprocess.TimeoutExpired("private arguments", 3)
        sent = []

        def write(line):
            frame = json.loads(line)
            if frame["method"] == "tools/call":
                sent.append(frame["params"]["name"])
                raise BrokenPipeError

        child.stdin.write.side_effect = write
        with patch("isolated_worker.subprocess.Popen", return_value=child) as launch:
            reader = pool.ReadPool(binary=sys.executable, workers=1)
            try:
                with self.assertRaises(pool.ReadError):
                    reader.submit("https://example.org/").result(5)
            finally:
                with self.assertRaisesRegex(pool.ReadError, "Worker cleanup failed"):
                    reader.close()
            launch.assert_called_once()
        self.assertEqual(sent, ["dashdom_navigate"])
        self.assertEqual(reader.stats()["cleanup_errors"], 1)
        self.assertEqual(reader.stats()["failed"], 1)
        self.assertEqual(reader.stats().get("retired_error", 0), 0)
        child.kill.assert_called_once()
        child.stdin.close.assert_called_once()
        with self.assertRaises(RuntimeError):
            reader.submit("https://example.org/again")

    def test_shutdown_cancels_waiters_but_drains_the_active_job(self):
        entered, release = Event(), Event()

        class Worker:
            def __init__(self, *_, **kwargs):
                pass

            def close(self):
                pass

        def one_read(worker, url, *_args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise AssertionError("The test did not release the active worker")
            return url

        with patch.object(pool, "Browser", Worker), patch.object(pool, "_read", one_read):
            with pool.ReadPool(workers=1) as reader:
                active = reader.submit("https://example.org/active")
                self.assertTrue(entered.wait(5))
                pending = reader.submit("https://example.org/pending")
                closer = Thread(target=reader.close, kwargs={"cancel_pending": True})
                closer.start()
                try:
                    self.assertFalse(wait([pending], 5).not_done)
                    self.assertTrue(pending.cancelled())
                    self.assertFalse(active.done())
                    self.assertTrue(closer.is_alive())
                    with self.assertRaises(RuntimeError):
                        reader.submit("https://example.org/closed")
                finally:
                    release.set()
                    closer.join(timeout=5)
                self.assertFalse(closer.is_alive())
                self.assertEqual(active.result(1), "https://example.org/active")
                self.assertEqual(reader.stats()["completed"], 1)
                self.assertEqual(reader.stats()["queued"], 0)

    def test_retirement_checks_linux_and_windows_peaks(self):
        job = SimpleNamespace(limits=lambda: SimpleNamespace(PeakProcessMemoryUsed=16 * 1024**2))
        worker = SimpleNamespace(_job=job, _proc=SimpleNamespace(pid=0))
        with patch.object(pool.sys, "platform", "win32"):
            self.assertTrue(pool._pressure(worker, 16))
            self.assertFalse(pool._pressure(worker, 17))
        with patch.object(pool.sys, "platform", "linux"), patch.object(
                Path, "read_text", return_value="VmRSS:\t320 kB\nVmHWM:\t2048 kB\n"):
            self.assertTrue(pool._pressure(worker, 2))
            self.assertFalse(pool._pressure(worker, 3))


@contextmanager
def site():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            server.trace.append((self.path, self.headers.get("Cookie")))
            if self.path == "/hold":
                server.arrived.set()
                server.release.wait(12)
            if self.path == "/jump":
                self.send_response(302)
                self.send_header("Location", server.destination)
                data = b""
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Set-Cookie", "prior=present; Path=/")
                data = b"""<h1>Static</h1><script>
                const old = localStorage.getItem('seen') || sessionStorage.getItem('seen');
                document.querySelector('h1').textContent = old ? 'Leaked state' : 'Script';
                localStorage.setItem('seen', '1');
                sessionStorage.setItem('seen', '1');
                </script>"""
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with LoopbackServer(Handler) as server:
        server.origin = f"http://127.0.0.1:{server.server_port}"
        server.trace, server.arrived, server.release = [], Event(), Event()
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.release.set()
            server.shutdown()
            thread.join()


@contextmanager
def fixture(binary, *sites, **options):
    origins = [s.origin for s in sites]
    native = pool.Browser

    def launch(path, **kwargs):
        if kwargs["allowed_origins"] not in [[origin] for origin in origins]:
            raise ValueError("Unexpected destination")
        return native(path, allow_private_network=True, **kwargs)

    with patch.object(pool, "Browser", launch), pool.ReadPool(binary, allowed_origins=origins, **options) as reader:
        try:
            yield reader
        finally:
            for s in sites:
                s.release.set()


class NativeTests(unittest.TestCase):
    binary = None

    def setUp(self):
        if not self.binary:
            self.skipTest("Supply --dashdom to run loopback fixtures")

    def test_default_worker_denies_private_network(self):
        with site() as s, pool.ReadPool(self.binary, workers=1) as reader:
            with self.assertRaises(pool.ReadError):
                reader.submit(s.origin + "/default").result(30)
            self.assertEqual(s.trace, [])

    def test_cookie_reset_reuse_and_idle_retirement(self):
        with site() as s, fixture(self.binary, s, workers=1, max_reads=2, idle_seconds=2) as reader:
            for i in range(3):
                result = reader.submit(s.origin + f"/{i}", selector="h1").result(30)
                self.assertEqual(result["texts"], ["Static"])
            self.assertEqual(s.trace, [("/0", None), ("/1", None), ("/2", None)])
            self.assertEqual(reader.stats()["started"], 2)
            self.assertEqual(reader.stats()["retired_limit"], 1)
            end = time.monotonic() + 6
            while not reader.stats().get("retired_idle") and time.monotonic() < end:
                time.sleep(0.05)
            self.assertEqual(reader.stats().get("retired_idle"), 1)

    def test_scripted_reads_get_fresh_storage_in_one_worker(self):
        with site() as s, fixture(self.binary, s, workers=1, javascript=True) as reader:
            tasks = [reader.submit(s.origin + path, selector="h1") for path in ("/one", "/two")]
            for task in tasks:
                self.assertEqual(task.result(30)["texts"], ["Script"])
            self.assertEqual(s.trace, [("/one", None), ("/two", None)])
            self.assertEqual(reader.stats()["started"], 1)
            self.assertEqual(reader.stats()["completed"], 2)

    def test_independent_scripted_workers_can_overlap_on_one_origin(self):
        with site() as s, fixture(self.binary, s, workers=2, per_origin=2, javascript=True) as reader:
            held = reader.submit(s.origin + "/hold", selector="h1")
            self.assertTrue(s.arrived.wait(30))
            other = reader.submit(s.origin + "/other", selector="h1")
            self.assertEqual(other.result(10)["texts"], ["Script"])
            self.assertFalse(held.done())
            s.release.set()
            self.assertEqual(held.result(15)["texts"], ["Script"])
            self.assertEqual(reader.stats()["started"], 2)
            self.assertEqual(s.trace, [("/hold", None), ("/other", None)])

    def test_saturated_origin_and_capacity_do_not_block_peer(self):
        with site() as a, site() as b, fixture(self.binary, a, b, capacity=3) as reader:
            first = reader.submit(a.origin + "/hold")
            self.assertTrue(a.arrived.wait(30))
            queued = reader.submit(a.origin + "/later")
            spare = reader.submit(a.origin + "/cancel")
            with self.assertRaises(BufferError):
                reader.submit(b.origin + "/full")
            self.assertTrue(spare.cancel())
            peer = reader.submit(b.origin + "/other")
            self.assertEqual(peer.result(10)["status"], 200)
            self.assertEqual(a.trace, [("/hold", None)])
            self.assertEqual(b.trace, [("/other", None)])
            self.assertFalse(queued.done())
            self.assertFalse(wait([spare], 1).not_done)
            a.release.set()
            for job in (first, queued):
                self.assertEqual(job.result(15)["status"], 200)
            self.assertEqual(a.trace[-1], ("/later", None))

    def test_redirect_is_confined_to_dispatch_origin(self):
        with site() as a, site() as b, fixture(self.binary, a, b, workers=1) as reader:
            self.assertEqual(reader.submit(b.origin + "/ok").result(30)["status"], 200)
            a.destination = b.origin + "/denied"
            with self.assertRaises(pool.ReadError):
                reader.submit(a.origin + "/jump").result(30)
            self.assertEqual(a.trace, [("/jump", None)])
            self.assertEqual(b.trace, [("/ok", None)])
            self.assertEqual(reader.stats()["retired_origin"], 1)
            self.assertEqual(reader.stats()["retired_error"], 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    args, rest = parser.parse_known_args()
    NativeTests.binary = args.dashdom.resolve(strict=True) if args.dashdom else None
    unittest.main(argv=[sys.argv[0], *rest])
