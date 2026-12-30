"""Local end-to-end checks of the source build's document content restrictions."""

from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integrations" / "clients"))
from dashdom import DashDOM, DashDOMError
from fixture_http import LoopbackServer


PAGES = {
    "/restricted": (["default-src 'none'; form-action 'none'; base-uri 'none'",
                     "script-src 'unsafe-inline' 'self'"], """
        <base href="/other/"><title>Restricted</title>
        <button onclick="document.title='Inline'">Save</button>
        <form action="/submit"><button>Send</button></form>
        <script>document.title='Script'</script>
        <script src="/external.js"></script>
        <script type="module" src="/module.js"></script>
    """),
    "/nonce": (["script-src 'unsafe-inline' 'nonce-AB9'; connect-src 'none'"], """
        <title>Initial</title>
        <button onclick="document.title='Unexpected'">Save</button>
        <script nonce="AB9">
            document.title = 'Allowed';
            fetch('/data').catch(() => document.title = 'Blocked');
        </script>
        <script nonce="ab9">document.title='Wrong case'</script>
        <script>document.title='Unexpected'</script>
    """),
    "/meta": (["script-src 'self' 'unsafe-inline'"], """
        <meta http-equiv="Content-Security-Policy" content="script-src-elem 'self'; base-uri 'none'">
        <base href="/other/"><title>Initial</title>
        <script src="external.js"></script>
        <script>document.title='Unexpected'</script>
    """),
    "/open": ([], "<title>Plain</title><script>document.title='Open'</script>"),
    "/external.js": ([], "document.title='External'"),
    "/module.js": ([], "document.title='Module'"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.seen.append(self.path)
        policies, body = PAGES.get(self.path, ([], "Unexpected request"))
        self.send_response(200)
        mime = "text/javascript" if self.path.endswith(".js") else "text/html"
        self.send_header("Content-Type", mime + "; charset=utf-8")
        for value in policies:
            self.send_header("Content-Security-Policy", value)
        self.end_headers()
        self.wfile.write(body.encode())


class BrowserPolicy(unittest.TestCase):
    def setUp(self):
        httpd = LoopbackServer(Handler)
        self.seen = httpd.seen = []
        self.origin = f"http://127.0.0.1:{httpd.server_port}"
        Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        browser = DashDOM(BINARY, allow_private_network=True)
        self.addCleanup(browser.close)
        self.tab = browser.tab()

    def test_https_only_rejects_http_before_transport(self):
        for command in ("navigate", "crawl"):
            result = subprocess.run(
                [BINARY, "--allow-private-network", "--https-only", "--json-errors",
                 command, self.origin + "/open"], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(result.stdout)
            self.assertEqual(json.loads(result.stderr)["diagnostic"]["code"], "policy")
        self.assertEqual(self.seen, [])

    def test_repeated_headers_and_navigation_reset(self):
        self.assertEqual(self.tab.read(self.origin + "/restricted")["title"], "Restricted")
        self.assertEqual(self.tab.click("button", "Save")["title"], "Restricted")
        with self.assertRaises(DashDOMError) as error:
            self.tab.click("button", "Send")
        self.assertEqual(error.exception.diagnostic["code"], "policy")
        self.assertEqual(self.tab.read(self.origin + "/open")["title"], "Open")
        self.assertEqual(self.seen, ["/restricted", "/open"])

    def test_nonce_and_fetch(self):
        self.assertEqual(self.tab.read(self.origin + "/nonce", idle_ms=100)["title"], "Blocked")
        self.assertEqual(self.tab.click("button", "Save")["title"], "Blocked")
        self.assertEqual(self.seen, ["/nonce"])

    def test_meta_policy_allows_local_script_and_blocks_base(self):
        self.assertEqual(self.tab.read(self.origin + "/meta")["title"], "External")
        self.assertEqual(self.seen, ["/meta", "/external.js"])

    def test_locator_pagination_requires_the_original_revision(self):
        self.tab.read(self.origin + "/restricted")
        first = self.tab.call("dashdom_extract", locator=True, selector="button", limit=1)
        self.assertEqual(first["next_offset"], 1)
        options = dict(locator=True, selector="button", offset=1)
        with self.assertRaises(DashDOMError):
            self.tab.call("dashdom_extract", **options)
        second = self.tab.call("dashdom_extract", **options, revision=first["revision"])
        self.assertEqual(second["elements"][0]["name"], "Send")
        self.tab.read(self.origin + "/open")
        with self.assertRaises(DashDOMError):
            self.tab.call("dashdom_extract", **options, revision=first["revision"])


if __name__ == "__main__":
    BINARY = sys.argv.pop(1)
    unittest.main()
