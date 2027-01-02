"""Offline CLI and MCP checks. Only this harness allows a loopback origin."""

import argparse
import asyncio
from contextlib import redirect_stdout
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "benchmarks")]
import needs_javascript as page
import needs_javascript_mcp as adapter
from compat import mcp_reads

BINARY = "dashdom"
DEVELOPMENT = False
COUNTER_SOURCE = None
TRAIN, INSTALL = page.EXAMPLES["train"], page.EXAMPLES["install"]
CUSTOM = ("https://example.com/sample?private=CANARY", "#result", "answer")
HANDLED_CLIENT_FAILURES = (
    b"new Worker('/missing').onerror=()=>{}",
    b"new EventSource('/missing').onerror=()=>{}",
)
PREVIEW = (b"<article>Intro</article>"
           + b"".join(f"<output>Row {i}</output>".encode() for i in range(8))
           + b'<output id="result">Loading</output>'
             b'<script>document.querySelector("#result").textContent="answer"</script>')


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.posts.append(self.path)
        self.send_error(405)

    def do_GET(self):
        if self.path == "/robots.txt":
            data, mime = b"User-agent: *\nDisallow: /denied\n", "text/plain"
        elif self.path == "/missing":
            self.send_error(404)
            return
        elif self.path == self.server.path:
            data, mime = self.server.document, "text/html"
            self.server.captures.append(sha256(data).digest())
        elif self.path == "/dashdom/routes.js":
            data, mime = (ROOT / "docs/routes.js").read_bytes(), "text/javascript"
        else:
            self.server.unknown.append(self.path)
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def rpc(*calls):
    records = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
    ]
    for i, (name, args) in enumerate(calls, start=3):
        records.append({"id": i, "method": "tools/call", "params": {"name": name, "arguments": args}})
    return BytesIO(b"".join(json.dumps(dict(row, jsonrpc="2.0")).encode() + b"\n" for row in records))


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.origin = f"http://127.0.0.1:{cls.site.server_port}"
        cls.command = [BINARY, "--allow-private-network", "--allow-origin", cls.origin]
        thread = Thread(target=cls.site.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(cls.site.server_close)
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.site.shutdown)

    def setUp(self):
        self.site.posts, self.site.unknown = [], []

    def tearDown(self):
        self.assertEqual(self.site.posts, [])
        self.assertEqual(self.site.unknown, [])

    def install(self, doc, target=CUSTOM):
        parts = urlsplit(target[0])
        self.site.path = parts._replace(scheme="", netloc="").geturl()
        self.site.document, self.site.captures = doc, []
        return self.origin + self.site.path

    async def native_pair(self, url, selector, expected, change=False):
        # Full MCP only sees these reviewed, local fixtures. Its two independent
        # requests must deliver identical bytes to count as a comparison.
        process = await asyncio.create_subprocess_exec(
            *self.command, "mcp", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=2_000_000)
        worker = mcp_reads.Worker(process, [])
        views, texts = [], []
        self.site.captures.clear()
        try:
            await asyncio.wait_for(worker.handshake(), 15)
            for scripted in (False, True):
                if change and scripted:
                    self.site.document += b"<!-- variant -->"
                session = "scripted" if scripted else "static"
                nav = await mcp_reads.call(worker, "dashdom_navigate", url=url, session_id=session,
                                           javascript=scripted, view="markdown", idle_ms=300)
                if nav is None:
                    return page.uncertain("navigation_failed"), views
                self.assertEqual(nav["url"], url)
                dom = await mcp_reads.call(worker, "dashdom_extract", selector=selector,
                                           session_id=session, text_only=True, limit=2)
                self.assertEqual(dom["url"], url)
                network = await mcp_reads.call(worker, "dashdom_network", session_id=session)
                if network["scheduled"] or network["truncated"] or network["events"]:
                    return page.uncertain("unexpected_script_traffic"), views
                views.append(nav["markdown"])
                texts.append(dom["texts"])
        finally:
            self.assertTrue(await worker.close())
        first, second = self.site.captures
        source = "identical_fixture" if first == second else "changed"
        return page.compare(*texts, expected, source), views

    def verify(self, target, doc, outcome, mode):
        public, selector, expected = target
        url = self.install(doc, target)
        result = page.read_crawl(self.command, url, selector, expected)
        self.assertEqual(result["outcome"], outcome, result)
        self.assertEqual(result["simplest_mode"], mode)
        digest = sha256(doc).digest()
        self.assertEqual(self.site.captures, [digest])
        # Redirect the adapter's browser invocation to the same fixed fixture.
        read = page.read_crawl

        def local(command, requested, css, value):
            self.assertEqual(command, [BINARY, "--https-only", "--allow-origin",
                                       "https://" + urlsplit(public).netloc])
            self.assertEqual(requested, public)
            return read(self.command, url, css, value)

        output = StringIO()
        request = rpc((adapter.NAME, {"selector": selector, "expected": expected}))
        with patch.object(page, "read_crawl", local), redirect_stdout(output):
            adapter.serve(BINARY, public, request)
        reply = json.loads(output.getvalue().splitlines()[-1])["result"]
        self.assertEqual(json.loads(reply["content"][0]["text"]), reply["structuredContent"])
        self.assertEqual(reply["structuredContent"], dict(result, reproduce=page.reproduction(*target)))
        self.assertNotIn("CANARY", output.getvalue())
        self.assertEqual(self.site.captures, [digest, digest])
        native, views = asyncio.run(self.native_pair(url, selector, expected))
        for key in ("outcome", "simplest_mode", "initial", "updated"):
            self.assertEqual(native.get(key), result.get(key), key)
        if outcome != "inconclusive":
            self.assertEqual(self.site.captures, [digest, digest])
        return views

    def test_train(self):
        views = self.verify(TRAIN, (ROOT / "docs/routes.html").read_bytes(),
                            "observed_only_after_scripts", "javascript")
        self.assertIn("Loading timetable…", views[0])
        self.assertNotIn(TRAIN[2], views[0])
        self.assertIn(TRAIN[2], views[1])

    def test_installation_document(self):
        self.verify(INSTALL, (ROOT / "docs/install.html").read_bytes(), "present_initially", "static")

    def test_dom_answer_missing_from_markdown(self):
        views = self.verify(CUSTOM, PREVIEW, "observed_only_after_scripts", "javascript")
        self.assertIn("Row 7", views[1])
        self.assertNotIn(CUSTOM[2], views[1])

    def test_counter_uses_element_ids_in_a_microtask(self):
        documents = [b'<button id="buttonTarget"><span id="spanTarget"></span></button>'
                     b'<script>queueMicrotask(() => { if (buttonTarget.contains(spanTarget)) '
                     b'spanTarget.textContent = 0 })</script>']
        if COUNTER_SOURCE:
            source = COUNTER_SOURCE.read_bytes()
            self.assertEqual(sha256(source).hexdigest(),
                             "cd1b6b2b4cac21bf36b8e9d490ade5bfe4527e215fb8395fdf222d8ba7ad80e5")
            documents.append(source)
        for document in documents:
            with self.subTest(sha256=sha256(document).hexdigest()):
                self.verify((CUSTOM[0], "body #spanTarget:not(title)", "0"), document,
                            "observed_only_after_scripts" if DEVELOPMENT else "absent_in_both",
                            "javascript" if DEVELOPMENT else None)

    def test_absent(self):
        self.verify(CUSTOM, b"<p id=result>unrelated answer</p>", "absent_in_both", None)

    def test_script_failure_overrides_initial_match(self):
        self.verify(CUSTOM, b"<p id=result>answer</p><script>throw Error('CANARY')</script>",
                    "inconclusive", None)

    def test_changed_source_despite_identical_text(self):
        url = self.install(PREVIEW)
        verdict, _ = asyncio.run(self.native_pair(url, *CUSTOM[1:], change=True))
        self.assertEqual(verdict, page.uncertain("source_changed"))
        self.assertEqual(page.compare([], ["answer"], "answer", "unknown"),
                         page.uncertain("source_unverified"))

    def test_custom_input_and_incomplete_evidence(self):
        # Preserve query and path case. Canonicalize only the DNS name and
        # default HTTPS port so a matching crawl URL can be checked exactly.
        public = "https://EXAMPLE.com:443/Sample?filter=CANARY"
        canonical = "https://example.com/Sample?filter=CANARY"
        url = self.install(PREVIEW)
        args = [*self.command, "crawl", url, "--max-pages", "1", "--max-depth", "0", "--javascript",
                "--compare-static", "--recover-scripts", "--idle-ms", "300", "--extract=#result"]
        report = json.loads(subprocess.check_output(args, timeout=30))
        self.assertEqual(page.interpret(report, canonical, CUSTOM[2]), page.uncertain("source_changed"))
        report["pages"][0]["url"] = canonical
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, stdout=json.dumps(report).encode())) as run:
            result = page.check(BINARY, public, *CUSTOM[1:])
        self.assertIn(canonical, run.call_args.args[0])
        self.assertEqual(result["outcome"], "observed_only_after_scripts")
        self.assertNotIn("CANARY", json.dumps(result))
        for obj, key in ((report, "blocked"), (report, "truncated"), (report["javascript"], "over_budget"),
                         (report["pages"][0]["script_issues"], "failed_sources")):
            with self.subTest(key=key), patch.dict(obj, {key: None}):
                self.assertEqual(page.interpret(report, canonical, CUSTOM[2])["outcome"], "inconclusive")

    def test_page_cannot_submit_a_form(self):
        for method in ("get", "post"):
            with self.subTest(method=method):
                url = self.install(('<p id=result>answer</p><form action="/submitted" method="' + method
                                    + '"></form><script>document.querySelector("form").submit()</script>').encode())
                result = page.read_crawl(self.command, url, *CUSTOM[1:])
                self.assertEqual(result["outcome"], "inconclusive", result)
                self.assertEqual(len(self.site.captures), 1)

    def test_blocked_requests(self):
        for script in (b'<script src="https://other.invalid/no.js"></script>',
                       b'<script src="/denied"></script>'):
            url = self.install(b"<p id=result>answer</p>" + script)
            result = page.read_crawl(self.command, url, *CUSTOM[1:])
            self.assertEqual(result["outcome"], "inconclusive", result)

    def test_caught_request_failures(self):
        if not DEVELOPMENT:
            self.skipTest("Requires development comparison diagnostics")
        for code in HANDLED_CLIENT_FAILURES:
            with self.subTest(code=code):
                self.verify(CUSTOM, b"<p id=result>answer</p><script>" + code + b"</script>",
                            "inconclusive", None)
        for code in (b"Promise.reject(Error('CANARY'))",
                     b"fetch('https://other.invalid/no').catch(()=>{})",
                     b"fetch('/missing').catch(()=>{})",
                     b"import('https://other.invalid/no.js').catch(()=>{})",
                     b"import('/missing').catch(()=>{})",
                     b"const xhr=new XMLHttpRequest();xhr.open('GET','/missing');xhr.send()"):
            with self.subTest(code=code):
                url = self.install(b"<p id=result>answer</p><script>" + code + b"</script>")
                result = page.read_crawl(self.command, url, *CUSTOM[1:])
                self.assertEqual(result["outcome"], "inconclusive", result)

    def test_source_diagnostics_are_opt_in(self):
        for code in (b"import('/missing').catch(()=>{})", *HANDLED_CLIENT_FAILURES):
            with self.subTest(code=code):
                url = self.install(b"<p id=result>answer</p><script>" + code + b"</script>")
                args = [*self.command, "crawl", url, "--max-pages", "1", "--max-depth", "0",
                        "--javascript", "--recover-scripts", "--idle-ms", "300", "--extract=#result"]
                report = json.loads(subprocess.check_output(args, timeout=30))
                self.assertEqual(report["pages"][0]["texts"], ["answer"])
                self.assertEqual(report["pages"][0]["script_issues"],
                                 {"exceptions": 0, "failed_sources": 0, "blocked_sources": 0})

    def test_callback_diagnostics_are_opt_in(self):
        callbacks = (
            (b"Loading", b"new MutationObserver(fail).observe(document.body,{attributes:true});"
                         b"document.body.id='changed'"),
            (b"answer", b"customElements.define('x-probe',class extends HTMLElement {"
                        b"connectedCallback(){fail()}});document.body.appendChild(document.createElement('x-probe'))"),
            (b"Loading", b"indexedDB.open('probe',1).onupgradeneeded=fail"),
        )
        for initial, callback in callbacks:
            with self.subTest(callback=callback):
                url = self.install(b"<p id=result>" + initial + b"</p><script>"
                                   b"function fail(){document.querySelector('#result').textContent='answer';"
                                   b"throw Error('CANARY')}" + callback + b"</script>")
                args = [*self.command, "crawl", url, "--max-pages", "1", "--max-depth", "0",
                        "--javascript", "--recover-scripts", "--idle-ms", "300", "--extract=#result"]
                ordinary = json.loads(subprocess.check_output(args, timeout=30))["pages"][0]
                self.assertEqual(ordinary["texts"], ["answer"])
                self.assertEqual(ordinary["script_issues"]["exceptions"], 0)
                if DEVELOPMENT:
                    result = page.read_crawl(self.command, url, *CUSTOM[1:])
                    self.assertEqual(result, page.uncertain("blocked_or_failed_script", "same_response"))

    def test_ambiguous_or_truncated(self):
        for before in (["value", "value"], ["v" * 1000 + "…"], None):
            result = page.compare(before, ["value"], "value", "same_response")
            self.assertEqual(result["outcome"], "inconclusive")

    def test_timeout_and_redaction(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("CANARY", 30)) as run:
            verdict = page.check(BINARY, *CUSTOM)
        self.assertEqual(verdict["reason"], "timeout")
        self.assertNotIn("CANARY", json.dumps(verdict))
        argv = run.call_args.args[0]
        self.assertIn("--compare-static", argv)
        self.assertNotIn("--observe-button", argv)
        self.assertNotIn("--allow-private-network", argv)
        self.assertNotIn(CUSTOM[2], argv)

    def test_reject_unsafe_inputs_before_browser(self):
        with patch.object(subprocess, "run") as run, redirect_stdout(StringIO()) as out:
            for url in ("http://example.com/", "https://127.0.0.1", "https://example.com:1234/",
                        "https://user@example.com/", "https://user@example.com:443/",
                        "https://test.local/", "https://localhost",
                        "https://example.com/#secret", "https://example.com\\@example.org/"):
                with self.assertRaises(ValueError):
                    page.check(BINARY, url, *CUSTOM[1:])
            fields = dict(selector="#result", expected="answer")
            requests = rpc(("dashdom_click", fields), (adapter.NAME, dict(fields, url=CUSTOM[0])),
                           (adapter.NAME, dict(fields, expected="")))
            adapter.serve(BINARY, TRAIN[0], requests)
            run.assert_not_called()
        rows = list(map(json.loads, out.getvalue().splitlines()))
        self.assertEqual(rows[1]["result"]["tools"], [adapter.TOOL])
        self.assertEqual([row["error"]["code"] for row in rows[2:]], [-32602] * 3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", default="dashdom")
    parser.add_argument("--development", action="store_true")
    parser.add_argument("--counter-source", type=Path, help="Also check the pinned offline counter HTML")
    args = parser.parse_args()
    BINARY, DEVELOPMENT, COUNTER_SOURCE = args.dashdom, args.development, args.counter_source
    unittest.main(argv=[sys.argv[0]], verbosity=2)
