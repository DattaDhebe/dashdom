"""Offline checks for the Rust Book replay. No browsers or installed book required."""
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mdbook as book

ORIGIN = "http://127.0.0.1:5555"
URL = ORIGIN + "/index.html"
LINK = dict(tag="a", text="The Rust Programming Language", href=ORIGIN + "/title-page.html")
THEME = dict(tag="button", text="Auto")


class RustBook(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = b"".join(b'<script src="' + name + b'"></script>\r\n'
                               for name in (b"toc.js", b"book-123abcd.js", b"searcher.js"))
        (self.root / "index.html").write_bytes(self.source)
        for name in ("toc.js", "book-123abcd.js", "searcher.js", "unused.js"):
            (self.root / name).write_bytes(b"// local script\r\n")
        self.files = book.snapshot(self.root)

    def test_fixture_only_serves_exact_snapshot_bytes(self):
        (self.root / "index.html").write_bytes(b"changed")
        with book.fixture(self.files) as (origin, requests):
            for path, status in (("/index.html", 200), ("/unused.js", 404), ("/../index.html", 404)):
                client = HTTPConnection(origin.removeprefix("http://"), timeout=3)
                client.request("GET", path)
                response = client.getresponse()
                self.assertEqual(response.status, status)
                if status == 200:
                    self.assertEqual(response.read(), self.source)
                client.close()
        self.assertEqual(requests, ["index.html", None, None])

    def test_invalid_asset_or_incomplete_book_rejected_before_serving(self):
        for name in ("../outside.js", "/book.js", "file:///file.js", "https://example.org/script.js"):
            (self.root / "index.html").write_bytes(self.source + f'<script src="{name}"></script>'.encode())
            with self.assertRaises(ValueError):
                book.snapshot(self.root)
        (self.root / "index.html").write_text("<main>Title only</main>")
        with self.assertRaises(ValueError):
            book.snapshot(self.root)

    @patch.object(book.subprocess, "run")
    def test_exact_active_chapter_theme_origin_and_quiet_window(self, command):
        def read(elements, scripted=True):
            command.return_value = subprocess.CompletedProcess([], 0, json.dumps(dict(url=URL, elements=elements)))
            return book.native("binary", ORIGIN, scripted)

        self.assertEqual(read([LINK, THEME]), "pass")
        args = command.call_args.args[0]
        self.assertEqual(args[1:4], ["--allow-private-network", "--allow-origin", ORIGIN])
        self.assertEqual(args[-2:], ["--idle-ms", "60"])
        for items in ([], [LINK], [THEME, LINK], [dict(LINK, href="/other"), THEME],
                      [LINK, dict(THEME, text="Light")], [LINK, THEME, THEME]):
            self.assertEqual(read(items), "mismatch")
        self.assertEqual(read([], False), "pass")
        self.assertIn("--no-js", command.call_args.args[0])
        self.assertEqual(read([LINK, THEME], False), "static_match")
        command.return_value = subprocess.CompletedProcess([], 1, "", '{"diagnostic":{"code":"javascript"}}')
        self.assertEqual(book.native("binary", ORIGIN, True), "javascript")

    def test_missing_script_requests_and_adapter_errors_cannot_pass(self):
        self.assertEqual(book.attempt(self.files, lambda _: "pass")["result"], "requests")
        self.assertEqual(book.attempt(self.files, lambda _: 1 / 0)["result"], "adapter")

    def test_browser_rejects_late_script_errors_other_origins_posts_and_sockets(self):
        browser = MagicMock()
        context = browser.new_context.return_value.__enter__.return_value
        page = context.new_page.return_value
        page.url = URL
        page.goto.return_value.status = 200
        page.locator.return_value.evaluate_all.return_value = [LINK, THEME]
        listeners = {}
        page.on.side_effect = lambda event, callback: listeners.update({event: callback})
        self.assertEqual(book.reference(browser, ORIGIN, self.files), "pass")
        page.wait_for_timeout.side_effect = lambda _: listeners["pageerror"]("private callback text")
        self.assertEqual(book.reference(browser, ORIGIN, self.files), "javascript")
        page.wait_for_timeout.side_effect = None
        for method, url in (("GET", "http://127.0.0.1:5556/toc.js"), ("GET", ORIGIN + "/other.js"),
                            ("POST", URL), ("GET", "https://example.org/")):
            route = MagicMock()
            route.request.method, route.request.url = method, url
            context.route.side_effect = lambda pattern, callback: callback(route)
            self.assertEqual(book.reference(browser, ORIGIN, self.files), "network")
            route.abort.assert_called_once()
            route.continue_.assert_not_called()
        context.route.side_effect = None
        socket = MagicMock()
        context.route_web_socket.side_effect = lambda pattern, callback: callback(socket)
        self.assertEqual(book.reference(browser, ORIGIN, self.files), "network")
        socket.close.assert_called_once()

    @patch.object(book.subprocess, "check_output", return_value="private path")
    @patch.object(book, "attempt")
    def test_reports_hashes_without_paths_source_or_public_credit(self, attempt, _):
        args = SimpleNamespace(book=self.root, dashdom=self.root / "toc.js", chrome=None)
        for static, scripted in (("pass", "pass"), ("static_match", "pass"), ("pass", "javascript")):
            attempt.side_effect = [dict(result=static), dict(result=scripted)]
            report = book.run(args)
            self.assertEqual(report["passed"], static == scripted == "pass")
            self.assertEqual(report["public_corpus_credit"], 0)
            self.assertIsNone(report["engines"]["dashdom"]["version"])
            self.assertEqual(report["inputs"]["index.html"], book.hashlib.sha256(self.source).hexdigest())
            self.assertNotIn(self.root.name, json.dumps(report))
            self.assertNotIn("local script", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
