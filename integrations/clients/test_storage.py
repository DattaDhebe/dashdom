"""Restart real DashDOM processes on an offline, two-origin preference fixture."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "benchmarks"))
sys.path.insert(0, str(HERE))
from dashdom import DashDOM
from fixture_http import LoopbackServer


class Preferences(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        body = b"""<p id="status"></p><script>
          if (location.pathname === "/set") {
            localStorage.setItem("theme", "dark");
            sessionStorage.setItem("language", "ja");
            localStorage.setItem("other", "not-saved");
          }
          if (location.pathname === "/clear") localStorage.clear();
          document.querySelector("p").textContent = [
            localStorage.getItem("theme") || "light",
            sessionStorage.getItem("language") || "en",
            localStorage.getItem("other") || "omitted",
            document.cookie || "empty"
          ].join(" ");
        </script>"""
        self.send_response(200)
        if self.path.startswith("/set"):
            self.send_header("Set-Cookie", "preview=private")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Persistence(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = Path(stack.enter_context(TemporaryDirectory()))
        self.directory = folder / "prefs"
        self.saved = self.directory / "dashdom-state.json"

        def site():
            httpd = stack.enter_context(LoopbackServer(Preferences))
            Thread(target=httpd.serve_forever, daemon=True).start()
            stack.callback(httpd.shutdown)
            return f"http://127.0.0.1:{httpd.server_port}"

        self.origin, self.other = site(), site()
        self.flags = [BINARY, "--allow-private-network", "--profile-dir", self.directory,
                      "--profile-origin", self.origin, "--persist-key", "theme", "--persist-key", "language"]

    def browser(self):
        return DashDOM(BINARY, allow_private_network=True, profile_dir=self.directory,
                       profile_origin=self.origin, persist_keys=["theme", "language"])

    def cli(self, path, flags=None, ok=True):
        proc = subprocess.run([*(flags or self.flags), "navigate", self.origin + path],
                              capture_output=True, timeout=30)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr.decode())
        if ok:
            return json.loads(proc.stdout)["text"]

    def test_cli_isolation_and_quota_validation(self):
        self.assertIn("dark ja", self.cli("/set?omit=private-query"))
        data = self.saved.read_bytes()
        for value in [b"not-saved", b"private", b"cookie", b"query", b"/set"]:
            self.assertNotIn(value, data)
        self.assertEqual(self.cli("/read"), "dark ja omitted empty")
        self.assertEqual(self.cli("/clear"), "light ja omitted empty")
        self.assertEqual(self.cli("/read"), "light ja omitted empty")
        self.cli("/read", self.flags[:-2], ok=False)
        self.cli("/read", [self.other if v == self.origin else v for v in self.flags], ok=False)
        self.saved.write_bytes(b"{" + b"x" * 1048576)
        self.cli("/read", ok=False)
        self.assertEqual(self.saved.stat().st_size, 1048577)

    def test_restart_across_mcp_clients_lock_and_erase(self):
        with self.browser() as b:
            b.tab("one").read(self.origin + "/set")
            self.cli("/read", ok=False)
        with self.browser() as b:
            def text(tab, origin):
                return b.tab(tab).call("dashdom_navigate", url=origin + "/read")["text"]
            self.assertEqual(text("one", self.other), "light en omitted empty")
            self.assertEqual(text("two", self.origin), "light en omitted empty")
            self.assertEqual(text("one", self.origin), "dark ja omitted empty")
        node = """
            import {DashDOM} from './dashdom.mjs';
            import assert from 'node:assert/strict';
            const [exe, dir, origin] = process.argv.slice(1);
            const b = await DashDOM.open(exe, {allowPrivateNetwork:true,
                profileDir:dir, profileOrigin:origin, persistKeys:['language','theme']});
            try {
                const tab = b.tab('one');
                const result = await tab.call('dashdom_navigate', {url:origin + '/read'});
                assert.equal(result.text, 'dark ja omitted empty');
                await tab.close();
            } finally { await b.close(); }
        """
        subprocess.run(["node", "--input-type=module", "-e", node, BINARY, self.directory,
                        self.origin], cwd=HERE, timeout=40, check=True)
        self.assertNotIn("one", json.loads(self.saved.read_bytes())["tabs"])
        with self.browser() as b:
            self.assertIn("light en", b.tab("one").call("dashdom_navigate", url=self.origin)["text"])


if __name__ == "__main__":
    BINARY = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
