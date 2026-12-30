"""Offline CLI checks. Optional native loopback demo and Playwright file viewer smoke test."""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from recorder import MAX_TRACE_BYTES, load_trace
from dashdom_devtools import capabilities, destination

BINARY = BROWSER = EXECUTABLE = None
REQUIRE = set()
REQUEST = dict(kind="request", at_us=3000, document=1, id=1, method="GET", resource="Fetch",
               status=200, cancelled=False, start_us=100, duration_us=800, elapsed_us=2500)
TRACE = dict(schema=1, dropped=3, events=[
    dict(kind="call", at_us=1000, tool="dashdom_navigate", duration_us=800, ok=True, code=None, stage=None),
    dict(kind="call", at_us=2500, tool="dashdom_wait", duration_us=1400, ok=False, code="timeout", stage="wait"),
    REQUEST,
    dict(REQUEST, id=2, status=404, start_us=200, duration_us=1500),
    dict(kind="console", at_us=3000, document=1, id=1, level="warn", argc=2),
    dict(kind="console", at_us=3000, document=1, id=2, level="error", argc=1),
    dict(kind="sample", at_us=3000, document=1, revision=2, status=200, history=1, redirects=0,
         controls=2, changed=1, removed=0, text_changed=True, title_changed=False, scheduled=False,
         truncated=True, console_dropped=1, cpu_us=4500, rss_bytes=8 * 1024**2,
         structure=dict(truncated=False, nodes=[
             dict(parent=None, tag="html"), dict(parent=0, tag="body"),
             dict(parent=1, tag="main"), dict(parent=2, tag="button")])),
    dict(REQUEST, at_us=4000, document=2, status=204, start_us=None, duration_us=None, elapsed_us=None),
])


class ViewerTests(unittest.TestCase):
    def test_doctor_requires_workflow_arguments_even_when_all_tools_exist(self):
        arguments = dict(navigate=["url", "view"], click=["target", "view"],
                         wait=["selector", "timeout_ms", "idle_ms"], history=[],
                         changes=["since"], network=["document_id", "after"], snapshot=[])
        properties = {name: {field: {} for field in ["session_id", *fields]}
                      for name, fields in arguments.items()}
        properties["navigate"]["view"] = {"enum": ["summary", "overview"]}
        properties["click"]["view"] = {"$ref": "#/$defs/View"}
        view = {"oneOf": [{"enum": ["full"]}, {"const": "overview"}]}
        tools = [dict(name="dashdom_" + name, inputSchema={"properties": props, "$defs": {"View": view}})
                 for name, props in properties.items()]
        self.assertEqual(capabilities(tools), dict(ready=True, timing=False, console=False, structure=False))
        for fields, field in [(properties["wait"], "idle_ms"), (properties["network"], "after"),
                              (properties["snapshot"], "session_id"), (view, "oneOf")]:
            removed = fields.pop(field)
            self.assertFalse(capabilities(tools)["ready"])
            fields[field] = removed

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.trace = self.root / "private-marker.json"
        self.trace.write_text(json.dumps(TRACE), encoding="utf-8")
        self.html = self.root / "session inspector.html"

    def cli(self, *args, error=False):
        result = subprocess.run([sys.executable, "-B", HERE / "dashdom_devtools.py", *args],
                                cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, int(error), result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("private-marker", result.stderr + result.stdout)
        if error:
            self.assertTrue(result.stderr.strip())
            self.assertEqual(result.stdout, "")
            return result.stderr
        else:
            self.assertEqual(result.stderr, "")
        return result.stdout

    def dashboard(self, trace):
        self.assertEqual(self.cli("dashboard", self.trace, "--output", self.html), "")
        html = self.html.read_text(encoding="utf-8")
        self.assertNotRegex(html, r"__TRACE__|__SCRIPT_HASH__|private-marker|origin_ns|https?://")
        data, = re.findall(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
        self.assertEqual(load_trace(data), trace)
        script, = re.findall(r"<script>(.*?)</script>", html, re.S)
        self.assertEqual(len(re.findall(r"<script\b", html)), 2)
        digest = b64encode(sha256(script.encode("utf-8")).digest()).decode("ascii")
        policy, = re.findall(r'<meta http-equiv="Content-Security-Policy" content="(.*?)">', html)
        directives = [part.strip() for part in policy.split(";")]
        self.assertIn("default-src 'none'", directives)
        self.assertIn(f"script-src 'sha256-{digest}'", directives)
        self.assertNotRegex(policy, r"(?:connect|img|frame|object)-src (?!'none')")
        return html

    def test_offline_summary_and_standalone_dashboard(self):
        self.assertEqual(json.loads(self.cli("inspect", self.trace)),
                         dict(schema=1, dropped=3, calls=2, failures=1, requests=3, samples=1, console=2))
        self.dashboard(TRACE)
        self.assertEqual(set(self.root.iterdir()), {self.trace, self.html})

    def test_offline_history_export(self):
        self.cli("benchmark", "--output", self.html)
        data, = re.findall(r'<script type="application/json" id="history">(.*?)</script>',
                           self.html.read_text(encoding="utf-8"), re.S)
        saved = json.loads((HERE.parents[1] / "docs/results/history.json").read_bytes())
        self.assertEqual(json.loads(data), saved)
        self.assertTrue(saved["builds"] and saved["releases"])

    def test_no_overwrite_or_capture_when_output_exists(self):
        original = self.trace.read_bytes()
        self.cli("dashboard", self.trace, "--output", self.trace, error=True)
        self.html.write_text("existing", encoding="utf-8")
        self.cli("dashboard", self.trace, "--output", self.html, error=True)
        # Reject the destination before attempting to resolve or start a worker.
        diagnostic = self.cli("trace", "--demo", "--binary", self.root / "missing", "--output", self.trace, error=True)
        self.assertIn("unused output", diagnostic)
        self.assertEqual(self.trace.read_bytes(), original)
        self.assertEqual(self.html.read_text(encoding="utf-8"), "existing")

    def test_untrusted_inputs_are_rejected_before_output(self):
        raw = self.trace.read_bytes()
        secret = "https://private-marker.invalid/value"
        for name, value in [
            ("unexpected URL", json.dumps(dict(TRACE, url=secret)).encode()),
            ("unknown resource", json.dumps(dict(TRACE, events=[dict(REQUEST, resource=secret)])).encode()),
            ("duplicate key", b'{"schema":1,' + raw[1:]),
            ("oversize", raw.ljust(MAX_TRACE_BYTES + 1)),
            ("bad encoding", b"\xff"),
        ]:
            with self.subTest(name=name):
                self.trace.write_bytes(value)
                self.cli("inspect", self.trace, error=True)
                self.cli("dashboard", self.trace, "--output", self.html, error=True)
                self.assertFalse(self.html.exists())

    def test_demo_startup_does_not_require_reverse_dns(self):
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected host lookup")), \
                patch("socket.gethostbyaddr", side_effect=AssertionError("unexpected reverse lookup")), \
                destination(None) as (url, origin):
            self.assertRegex(origin, r"^http://127\.0\.0\.1:[1-9][0-9]*$")
            self.assertEqual(url, origin + "/")

    def test_loopback_demo(self):
        if BINARY is None:
            self.skipTest("Supply a native binary for demo capture")
        features = json.loads(self.cli("doctor", "--binary", BINARY))
        self.assertTrue(features["ready"])
        for key in REQUIRE:
            self.assertTrue(features[key], key)
        self.trace.unlink()
        stdout = self.cli("trace", "--demo", "--binary", BINARY, "--output", self.trace)
        report = json.loads(stdout)
        self.assertIs(report.pop("failed"), False)
        self.assertGreater(int(report.pop("origin_ns")), 0)
        self.assertEqual(report, dict(schema=1, dropped=0, calls=3, failures=0, requests=2,
                                      samples=2, console=2 if features["console"] else 0))
        self.assertEqual(json.loads(self.cli("inspect", self.trace)), report)
        raw = self.trace.read_text(encoding="utf-8")
        trace = load_trace(raw)
        html = self.dashboard(trace)
        self.assertNotRegex(stdout + raw + html, r"127\.0\.0\.1|private-fixture|Private schedule|/slow|/fast|https?://")
        events = trace["events"]
        self.assertEqual([e["tool"] for e in events if e["kind"] == "call"],
                         ["dashdom_navigate", "dashdom_click", "dashdom_wait"])
        initial, last = [e for e in events if e["kind"] == "sample"]
        self.assertGreater(last["revision"], initial["revision"])
        self.assertTrue(last["text_changed"])
        if features["structure"]:
            tags = [node["tag"] for node in last["structure"]["nodes"]]
            self.assertIn("button", tags)
            self.assertNotIn("script", tags)
        for event in (e for e in events if e["kind"] == "request"):
            self.assertEqual((event["resource"], event["method"], event["status"]), ("Fetch", "GET", 200))
            if features["timing"]:
                self.assertGreater(event["duration_us"], 0)
                self.assertLessEqual(event["start_us"] + event["duration_us"], event["elapsed_us"])
            else:
                self.assertIsNone(event["start_us"])
        console = [(e["level"], e["argc"]) for e in events if e["kind"] == "console"]
        self.assertEqual(console, [("info", 1), ("warn", 2)] if features["console"] else [])

    def test_live_metadata_matches_saved_observations(self):
        if BINARY is None:
            self.skipTest("Supply a native binary for demo capture")
        output = self.root / "live.json"
        result = subprocess.run([sys.executable, "-B", HERE / "dashdom_devtools.py", "trace",
                                 "--binary", BINARY, "--demo", "--follow", "1", "--output", output],
                                cwd=self.root, capture_output=True, text=True, timeout=30, check=True)
        self.assertFalse(json.loads(result.stdout)["failed"])
        live = [json.loads(line) for line in result.stderr.splitlines()]
        self.assertNotRegex(result.stderr, r"127\.0\.0\.1|private-fixture|Private schedule|/slow|/fast|https?://")
        events = load_trace(output.read_bytes())["events"]
        self.assertEqual(live, [{k: v for k, v in row.items() if k != "structure"}
                                for row in events if row["kind"] != "call"])
        self.assertEqual(sum(row["kind"] == "request" for row in live), 2)
        self.assertGreaterEqual(sum(row["kind"] == "sample" for row in live), 3)
        if "structure" in REQUIRE:
            self.assertIn("structure", events[-1])

    def test_offline_ui(self):
        if BROWSER is None:
            self.skipTest("Supply --browser to check the generated file in Playwright")
        from playwright.sync_api import sync_playwright
        self.dashboard(TRACE)
        with sync_playwright() as pw:
            engine = pw.firefox if BROWSER == "firefox" else pw.chromium
            options = dict(headless=True, proxy={"server": "http://127.0.0.1:1"})
            if EXECUTABLE:
                options["executable_path"] = str(EXECUTABLE)
            elif BROWSER in ("edge", "chrome"):
                options["channel"] = "msedge" if BROWSER == "edge" else "chrome"
            if BROWSER != "firefox":
                options["chromium_sandbox"] = True
            browser = engine.launch(**options)
            try:
                context = browser.new_context(offline=True, service_workers="block", reduced_motion="reduce")
                unexpected = []
                address = self.html.resolve().as_uri()
                context.on("request", lambda req: unexpected.append(req.resource_type) if req.url != address else None)
                page = context.new_page()
                page.on("pageerror", lambda _: unexpected.append("script error"))
                page.set_default_timeout(4000)
                page.goto(address)
                self.assertIn("earlier events discarded", page.locator("#notice").inner_text())
                for width in (1280, 360):
                    page.set_viewport_size({"width": width, "height": 740})
                    self.check_views(page)
                self.assertEqual(len(context.pages), 1)
                self.assertEqual(unexpected, [])
            finally:
                browser.close()

    def check_views(self, page):
        rows = page.locator("tbody tr")
        errors = page.locator("#errors")
        docs = page.locator("#document")
        for kind, count in (("call", 2), ("request", 2), ("sample", 1), ("console", 2)):
            button = page.locator(f'nav button[data-kind="{kind}"]')
            button.click()
            self.assertEqual(button.get_attribute("aria-pressed"), "true")
            self.assertEqual(rows.count(), count)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
            if kind == "sample":
                self.assertFalse(errors.is_visible())
                self.assertIn("8.00", rows.inner_text())
                self.assertTrue(page.locator("#tree").is_visible())
                button = page.locator("#outline div", has_text="<button>")
                self.assertFalse(button.is_visible())
                page.locator("#outline summary", has_text="<main>").click()
                self.assertTrue(button.is_visible())
                continue
            errors.check()
            self.assertEqual(rows.count(), 1)
            self.assertIn({"call": "timeout", "request": "404", "console": "error"}[kind], rows.inner_text())
            if kind == "request":
                self.assertEqual(rows.locator(".span").count(), 1)
                docs.select_option("2")
                self.assertTrue(page.locator("#empty").is_visible())
                errors.uncheck()
                self.assertIn("204", rows.inner_text())
                self.assertIn("Timing unavailable", page.locator("thead").inner_text())
                self.assertEqual(rows.locator(".span").count(), 0)
                docs.select_option("1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--browser", choices=("chromium", "chrome", "edge", "firefox"))
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--require-timing", action="store_true")
    parser.add_argument("--require-console", action="store_true")
    parser.add_argument("--require-structure", action="store_true")
    args, remaining = parser.parse_known_args()
    BINARY = args.binary.resolve(strict=True) if args.binary else None
    BROWSER = args.browser
    EXECUTABLE = args.executable.resolve(strict=True) if args.executable else None
    if EXECUTABLE and not BROWSER:
        parser.error("Supply --browser with --executable")
    REQUIRE = {name for name in ("timing", "console", "structure") if getattr(args, "require_" + name)}
    if REQUIRE and not BINARY:
        parser.error("Supply a binary before --require-* options")
    unittest.main(argv=[sys.argv[0], *remaining])
