"""Test both clients offline. Supply a source build to add a real loopback workflow."""

from contextlib import chdir
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from dashdom import DashDOM, DashDOMError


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
    def test_loopback(self):
        if BINARY is None:
            self.skipTest("Supply a source-built DashDOM executable for live tests")
        with tempfile.TemporaryDirectory(dir=HERE) as tmp, chdir(tmp), \
                ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as site:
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
