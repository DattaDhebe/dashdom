"""Project configuration and native MCP discovery in disposable directories only."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
from queue import Queue
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import tomllib
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from fixture_http import LoopbackServer


PATHS = {
    "claude": ".mcp.json", "codex": ".codex/config.toml",
    "cursor": ".cursor/mcp.json", "gemini": ".gemini/settings.json",
    "copilot": ".vscode/mcp.json",
}


@contextmanager
def stdio(*command):
    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    incoming = Queue()

    def read():
        for line in child.stdout:
            incoming.put(json.loads(line))
        incoming.put(None)

    thread = Thread(target=read, daemon=True)
    thread.start()
    try:
        sequence = 0

        def request(method, **params):
            nonlocal sequence
            sequence += 1
            message = dict(jsonrpc="2.0", method=method, params=params)
            if not method.startswith("notifications/"):
                message["id"] = sequence
            child.stdin.write(json.dumps(message).encode() + b"\n")
            child.stdin.flush()
            if "id" in message:
                result = incoming.get(timeout=15)
                if not result or result.get("id") != sequence:
                    raise AssertionError("MCP response did not match request")
                return result

        version = "2025-11-25"
        response = request("initialize", protocolVersion=version, capabilities={},
                           clientInfo=dict(name="setup-check", version="1.0"))
        if response["result"]["protocolVersion"] != version:
            raise AssertionError("unexpected MCP version")
        request("notifications/initialized")
        yield request
    finally:
        child.stdin.close()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise
        finally:
            thread.join(timeout=3)
            child.stdout.close()
        if child.returncode:
            raise AssertionError(f"MCP exit code {child.returncode}")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Cookie")))
        body = b"""<title>Board</title><article><h1>Schedule</h1><p>Train 57 to Kyoto</p></article>
            <table><thead><tr><th>Train</th></tr></thead><tbody><tr><td>57</td></tr></tbody></table>
            <div id="wrap">Visible <textarea>private-fixture</textarea></div>
            <script>document.title='Script ran';fetch('/unexpected')</script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Set-Cookie", "fixture=1; Path=/")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Setup(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="dashdom project ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def cli(self, *args, ok=True):
        result = subprocess.run([BINARY, *args], cwd=self.root, capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=20)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        self.assertNotIn(b"private-fixture", result.stdout + result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def test_preview_apply_and_repeat(self):
        flags = ("--allow-origin", "https://Example.org/", "setup", "--agent", "all",
                 "--current-exe", "--https-only", "--allow-origin", "https://test.example:8443")
        preview = self.cli(*flags)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual({row["agent"]: row["path"] for row in preview["clients"]}, PATHS)
        self.assertEqual(preview["access"], "reader")
        self.assertTrue(all(row["status"] == "missing" for row in preview["clients"]))
        installed = self.cli(*flags, "--apply")
        self.assertTrue(all(row["status"] == "created" for row in installed["clients"]))
        for entry in preview["clients"]:
            path = self.root / entry["path"]
            self.assertEqual(path.read_bytes(), entry["configuration"].encode())
            if entry["agent"] == "codex":
                server = tomllib.loads(entry["configuration"])["mcp_servers"]["dashdom"]
            else:
                key = "servers" if entry["agent"] == "copilot" else "mcpServers"
                server = json.loads(entry["configuration"])[key]["dashdom"]
                self.assertEqual(server.pop("type"), "stdio")
            self.assertEqual(set(server), {"command", "args"})
            self.assertTrue(Path(server["command"]).samefile(BINARY))
            self.assertEqual(server["args"], ["mcp", "--access", "reader", "--https-only",
                             "--allow-origin=https://example.org", "--allow-origin=https://test.example:8443"])
            with stdio(server["command"], *server["args"]) as rpc:
                tools = rpc("tools/list")["result"]["tools"]
                self.assertEqual([tool["name"] for tool in tools], ["dashdom_read"])
        again = self.cli(*flags, "--apply")
        self.assertTrue(all(row["status"] == "unchanged" for row in again["clients"]))

    def test_explicit_browser_profile(self):
        report = self.cli("setup", "--agent", "codex", "--access", "browser", "--apply")
        self.assertEqual(len(report["clients"]), 1)
        config = tomllib.loads((self.root / PATHS["codex"]).read_text())
        server = config["mcp_servers"]["dashdom"]
        self.assertEqual(server, dict(command="dashdom", args=["mcp", "--access", "browser"]))
        with stdio(BINARY, *server["args"]) as rpc:
            tools = {tool["name"] for tool in rpc("tools/list")["result"]["tools"]}
            self.assertIn("dashdom_interact", tools)
            self.assertNotIn("dashdom_read", tools)

    def test_existing_settings_are_never_exposed_or_replaced(self):
        path = self.root / PATHS["gemini"]
        path.parent.mkdir()
        original = b'{"existing":"private-fixture"}'
        path.write_bytes(original)
        report = self.cli("setup", "--agent", "all", "--apply", ok=False)
        self.assertTrue(report["conflict"])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(self.root.iterdir()), [path.parent])
        self.assertEqual(sum(row["status"] == "conflict" for row in report["clients"]), 1)

    def test_no_implicit_privilege_or_invalid_origins(self):
        for flags in (["--allow-private-network"], ["--allow-cross-origin-modules"],
                      ["--allow-origin", "https://example.org/path"], ["--profile-dir", "profile"],
                      ["--allow-origin", "http://localhost"], ["--dns-recheck-seconds", "30"],
                      ["--https-only", "--allow-origin", "http://example.org"]):
            self.cli("setup", "--agent", "claude", "--apply", *flags, ok=False)
        self.cli("mcp", "--access", "reader", "--profile-dir", "profile", ok=False)
        self.cli("mcp", "--access", "reader", "--allow-cross-origin-modules", ok=False)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_refuses_linked_parent(self):
        alternate = self.root / "elsewhere"
        alternate.mkdir()
        try:
            (self.root / ".cursor").symlink_to(alternate, target_is_directory=True)
        except OSError:
            self.skipTest("directory links are unavailable")
        self.cli("setup", "--agent", "cursor", "--apply", ok=False)
        self.assertEqual(list(alternate.iterdir()), [])

    def test_reader_has_no_actions_scripts_or_shared_cookies(self):
        with LoopbackServer(Handler) as server:
            server.requests = []
            thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                url = origin + "/board"
                with stdio(BINARY, "--allow-private-network", "--allow-origin", origin,
                           "mcp", "--access", "reader") as rpc:
                    for tool, args in [("dashdom_click", {}), ("dashdom_navigate", dict(url=url)),
                                       ("dashdom_read", dict(url=url, javascript=True)),
                                       ("dashdom_read", dict(url=url, session_id="secret")),
                                       ("dashdom_read", dict(url="http://127.0.0.1:1/"))]:
                        response = rpc("tools/call", name=tool, arguments=args)
                        self.assertTrue("error" in response or response["result"]["isError"])
                    self.assertEqual(server.requests, [])
                    for _ in range(2):
                        result = rpc("tools/call", name="dashdom_read", arguments=dict(url=url))["result"]
                        self.assertFalse(result.get("isError"), result)
                        data = result["structuredContent"]
                        self.assertEqual(data["title"], "Board")
                        self.assertIn("Train 57 to Kyoto", data["text"])
                        self.assertNotIn("private-fixture", json.dumps(data))
                    for args in [dict(query="Train 57", selector="#wrap", limit=8),
                                 dict(format="article", limit=1), dict(format="table")]:
                        result = rpc("tools/call", name="dashdom_read", arguments=dict(url=url, **args))["result"]
                        self.assertFalse(result.get("isError"), result)
                        self.assertNotIn("private-fixture", json.dumps(result))
                        data = result["structuredContent"]
                        if "selector" in args:
                            self.assertEqual(data["matches"][0]["text"], "Visible")
                            self.assertIsNotNone(data["match_offset"])
                        elif args["format"] == "article":
                            self.assertEqual(data["blocks"][0]["text"], "Schedule")
                            self.assertEqual(data["next_offset"], 1)
                        else:
                            self.assertEqual(data["columns"], ["Train"])
                            self.assertEqual(data["rows"], [["57"]])
                self.assertEqual(server.requests, [("/board", None)] * 5)
            finally:
                server.shutdown()
                thread.join(timeout=5)


if __name__ == "__main__":
    BINARY = Path(sys.argv.pop(1)).resolve(strict=True)
    unittest.main()
