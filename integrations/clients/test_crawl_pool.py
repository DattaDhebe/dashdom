"""Offline scheduler tests. Supply --dashdom to also use temporary loopback sites."""

import argparse
from contextlib import contextmanager
import io
import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import crawl_pool as cp
from fixture_http import LoopbackServer

ROOT = Path(__file__).resolve().parents[2] / "target"
ROWS = """domain,url
example.org,https://one.example.org/start
example.org,https://two.example.org/start
example.net,https://example.net/start
"""


def report(**changes):
    data = dict(robots_status=200, delay_ms=2000, blocked=0, truncated=False,
                pages=[{"text": "private-marker"}], progress=dict(pending=0, skipped_queries=0))
    return json.dumps({**data, **changes}).encode()


class Files(unittest.TestCase):
    def setUp(self):
        ROOT.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "run"


class Offline(Files):
    def setUp(self):
        super().setUp()
        self.manifest = self.root / "sites.csv"
        self.manifest.write_text(ROWS)
        self.binary = self.root / "fake.exe"
        self.binary.write_bytes(b"synthetic")
        self.options = cp.Options(workers=1)
        self.jobs = cp.plan(self.manifest, self.options)
        deny = patch.object(cp.subprocess, "run", side_effect=AssertionError("Unexpected process"))
        self.addCleanup(deny.stop)
        deny.start()

    def test_offline_default_and_bounds(self):
        with patch("sys.stdout", new=io.StringIO()) as out:
            self.assertEqual(cp.main([str(self.manifest)]), 0)
        self.assertEqual(json.loads(out.getvalue()), dict(sites=3, workers=2, per_domain=1, max_documents=15))
        for setting in (dict(workers=9), dict(per_domain=3), dict(max_pages=101),
                        dict(delay_ms=0), dict(max_depth=-1), dict(timeout=0), dict(workers=True)):
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                cp.Options(**setting)
        with self.assertRaises(ValueError):
            cp.plan(self.manifest, cp.Options(page_budget=14))

    def test_explicit_domains_and_unique_origins(self):
        for extra in ["example.org,https://ONE.EXAMPLE.ORG:443/other", "example.org,https://notexample.org/",
                      "one.example.org,https://docs.one.example.org/", "example.org,https://person@example.org/",
                      "example.org,http://example.org/", "example.org,https://example.org/?q=secret",
                      "example.org,https://example.org/#test", "example.org,--allow-private-network",
                      "example.org,https://example.org/,--javascript", "127.0.0.1,https://127.0.0.1/"]:
            self.manifest.write_text(ROWS + extra)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                cp.plan(self.manifest, self.options)
        self.manifest.write_text("domain,url\n" + "".join(
            f"example.org,https://site{i}.example.org/\n" for i in range(65)))
        with self.assertRaises(ValueError):
            cp.plan(self.manifest, cp.Options(page_budget=1000))

    def test_saturated_domain_leaves_room_for_peer(self):
        started, release = Event(), Event()
        order = []
        states = [{"status": "pending"} for _ in self.jobs]

        def launch(i):
            if i == 0:
                started.set()
                self.assertTrue(release.wait(5))
            elif i == 2:
                self.assertTrue(started.wait(5))
                order.append(i)
                release.set()
            else:
                self.assertTrue(release.is_set())
                order.append(i)
            return {"status": "timeout" if i == 0 else "failed"}

        cp.schedule(self.jobs, cp.Options(), states, launch, lambda: None)
        self.assertEqual(order, [2, 1])
        self.assertEqual([r["status"] for r in states], ["timeout", "failed", "failed"])

    def test_worker_arguments_and_minimal_summary(self):
        with patch.object(cp.subprocess, "run", return_value=Mock(returncode=0, stdout=report())) as run:
            result = cp.crawl(self.binary, self.jobs[0], self.out, self.options)
        args = run.call_args.args[0]
        self.assertEqual(args[1:6], ["--https-only", "--allow-origin=https://one.example.org", "crawl",
                                     "https://one.example.org/start", "--concurrency"])
        self.assertEqual(args[6:9], ["1", "--retries", "0"])
        self.assertFalse({"--allow-private-network", "--javascript", "--sitemaps"} & set(args))
        self.assertEqual(run.call_args.kwargs["timeout"], 120)
        self.assertNotIn("shell", run.call_args.kwargs)
        self.assertEqual(result["status"], "done")
        self.assertNotIn("private-marker", json.dumps(result))
        for kwargs, status in [(dict(pages=[], blocked=1), "denied"), (dict(truncated=True), "limited"),
                               (dict(pages=[{"error": "http_status"}]), "partial")]:
            self.assertEqual(cp.summary(json.loads(report(**kwargs)), self.options)["status"], status)

    def test_failures_never_publish_output_or_retry(self):
        for worker, expected in [(Mock(returncode=1, stdout=b"private-marker"), "failed"),
                                 (Mock(returncode=0, stdout=b"invalid"), "failed"),
                                 (Mock(returncode=0, stdout=report(pages=[{}] * 6)), "failed"),
                                 (subprocess.TimeoutExpired("private-marker", 1), "timeout")]:
            with patch.object(cp.subprocess, "run", side_effect=[worker]) as run:
                result = cp.crawl(self.binary, self.jobs[0], self.out, self.options)
            self.assertEqual(result, {"status": expected})
            self.assertEqual(run.call_count, 1)

    def test_interrupt_resumes_only_never_started_sites(self):
        with patch.object(cp, "crawl", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            cp.batch(self.jobs, self.options, self.binary, self.out, False)
        state = (self.out / "batch.json").read_text()
        self.assertNotIn("https", state)
        self.assertEqual([r["status"] for r in json.loads(state)["sites"]],
                         ["interrupted", "pending", "pending"])
        with self.assertRaises(ValueError):
            cp.batch(self.jobs[::-1], self.options, self.binary, self.out, True)
        with self.assertRaises(ValueError):
            cp.batch(self.jobs, cp.Options(workers=1, max_pages=3), self.binary, self.out, True)
        with patch.object(cp, "crawl", return_value={"status": "failed"}) as run:
            cp.batch(self.jobs, self.options, self.binary, self.out, True)
            cp.batch(self.jobs, self.options, self.binary, self.out, True)
        self.assertEqual([call.args[1] for call in run.call_args_list], self.jobs[1:])
        self.binary.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            cp.batch(self.jobs, self.options, self.binary, self.out, True)

    def test_failed_reservation_and_concurrent_writer_cannot_start_work(self):
        launch = Mock()
        with self.assertRaises(OSError):
            cp.schedule(self.jobs, self.options, [{"status": "pending"} for _ in self.jobs],
                        launch, Mock(side_effect=OSError))
        launch.assert_not_called()
        self.out.mkdir()
        (self.out / ".active").touch()
        with self.assertRaises(FileExistsError):
            cp.batch(self.jobs, self.options, self.binary, self.out, True)


@contextmanager
def local_site(robots=200):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            server.requests.append(self.path)
            code, body = 200, b"<h1>Local</h1>"
            if self.path == "/robots.txt":
                code, body = robots, b"User-agent: *\nDisallow: /blocked\n"
            if self.path == "/links":
                body = b'<a href="/next">Next</a><a href="/blocked">Blocked</a>'
            if self.path == "/hold":
                server.release.wait(15)
                return
            self.send_response(code)
            self.send_header("Content-Type", "text/plain" if self.path == "/robots.txt" else "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with LoopbackServer(Handler) as server:
        server.origin = "http://127.0.0.1:" + str(server.server_port)
        server.requests, server.release = [], Event()
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server
        finally:
            server.release.set()
            server.shutdown()
            thread.join()


class Native(Files):
    binary = None

    def setUp(self):
        if not self.binary:
            self.skipTest("Supply --dashdom for loopback tests")
        super().setUp()

    def local(self, targets, *, timeout=30, pages=5):
        jobs = [(str(i), s.origin, s.origin + path) for i, (s, path) in enumerate(targets)]
        command, popen, workers = cp.command, subprocess.Popen, []

        def local_command(binary, job, output, options):
            self.assertIn(job, jobs)
            args = command(binary, job, output, options)
            self.assertEqual(args[1:3], ["--https-only", "--allow-origin=" + job[1]])
            args[1] = "--allow-private-network"
            return args

        def spawn(*args, **kwargs):
            proc = popen(*args, **kwargs)
            workers.append(proc)
            return proc

        options = cp.Options(max_pages=pages, delay_ms=500, timeout=timeout)
        with patch.object(cp, "command", local_command), patch.object(subprocess, "Popen", spawn):
            results = cp.batch(jobs, options, self.binary, self.out, False)
        self.assertEqual(len(workers), len(targets))
        self.assertTrue(all(p.poll() is not None for p in workers))
        return results, workers

    def test_native_robots_success_denial_and_process_failure(self):
        with local_site() as good, local_site(503) as bad, local_site() as denied:
            results, workers = self.local([(good, "/"), (bad, "/"), (denied, "/blocked")])
            self.assertEqual([s["status"] for s in results], ["done", "failed", "denied"])
            self.assertTrue(any(p.returncode != 0 for p in workers))
            self.assertEqual(good.requests, ["/robots.txt", "/"])
            self.assertEqual(bad.requests, ["/robots.txt"])
            self.assertEqual(denied.requests, ["/robots.txt"])
            self.assertTrue((self.out / "site-001/pages.jsonl").is_file())

    def test_native_budget_keeps_an_independent_resume_point(self):
        with local_site() as site:
            results, _ = self.local([(site, "/links")], pages=1)
            self.assertEqual(results[0]["status"], "limited")
            self.assertEqual(results[0]["pending"], 1)
            checkpoint = self.out / "site-001/batch-001.json"
            subprocess.run([self.binary, "--allow-private-network", "--allow-origin=" + site.origin,
                            "crawl", site.origin + "/links", "--concurrency", "1", "--resume", checkpoint,
                            "--output", self.root / "continued"], capture_output=True, check=True, timeout=30)
            self.assertEqual(site.requests, ["/robots.txt", "/links", "/robots.txt", "/next"])

    def test_native_timeout_terminates_worker(self):
        with local_site() as site:
            results, workers = self.local([(site, "/hold")], timeout=3)
            self.assertEqual(results, [{"status": "timeout"}])
            self.assertNotEqual(workers[0].returncode, 0)
            self.assertEqual(site.requests, ["/robots.txt", "/hold"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dashdom", type=Path)
    args, remaining = parser.parse_known_args()
    Native.binary = args.dashdom
    unittest.main(argv=[sys.argv[0], *remaining])
