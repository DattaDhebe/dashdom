"""Read a local JavaScript fixture through the official MCP Inspector CLI."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Thread

VERSION = "2.21.0"
TOOLS = {
    "dashdom_" + tool for tool in (
        "navigate snapshot text article table controls changes extract fill select click "
        "press interact click_link wait workflow network history go_back go_forward close_page close_session"
    ).split()
}


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        pages = {
            "/": ("text/html", """<!doctype html><title>Express</title>
                <main>Loading</main><script>
                fetch('/train').then(response => response.text()).then(name => {
                  document.querySelector('main').textContent = name;
                });
                </script>"""),
            "/train": ("text/plain", "東京 → 京都"),
        }
        if self.path not in pages:
            return self.send_error(404)
        mime, text = pages[self.path]
        body = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def check(binary, prefix, work, site):
    package = prefix.resolve(strict=True) / "node_modules/@modelcontextprotocol/inspector"
    metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
    if metadata["name"] != "@modelcontextprotocol/inspector" or metadata["version"] != VERSION:
        raise RuntimeError(f"Expected MCP Inspector {VERSION}")
    config = work / "session.json"
    config.write_text(json.dumps({"mcpServers": {"local": {
        "command": str(binary.resolve(strict=True)), "args": ["--allow-private-network", "mcp"],
    }}}), encoding="utf-8")
    # Keep the operator's existing profiles, server catalog and provider variables out of this run.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC", "TEMP", "TMP", "TMPDIR", "LANG",
    }}
    env.update(HOME=str(work), USERPROFILE=str(work), APPDATA=str(work), LOCALAPPDATA=str(work))

    def request(method, *args):
        cmd = ["node", str(package / metadata["bin"]["mcp-inspector"]), "--cli",
               "--config", str(config), "--server", "local", "--format", "json", "--method", method, *args]
        result = subprocess.run(cmd, cwd=work, env=env, timeout=45, capture_output=True)
        if result.returncode:
            raise RuntimeError(f"{method} failed: {result.stderr.decode(errors='replace')[-450:]}")
        return json.loads(result.stdout)["result"]

    listed = request("tools/list")["tools"]
    names = {item["name"] for item in listed}
    if not TOOLS.issubset(names) or len(names) != len(listed):
        raise RuntimeError("Missing or duplicate DashDOM tools")
    url = f"http://127.0.0.1:{site.server_port}/"
    params = {"url": url, "idle_ms": 100, "view": "text"}
    result = request("tools/call", "--tool-name", "dashdom_navigate", "--tool-args-json", json.dumps(params))
    data = result["structuredContent"]
    if (result.get("isError") or json.loads(result["content"][0]["text"]) != data
            or data["url"] != url or data["title"] != "Express" or data["text"] != "東京 → 京都"
            or site.requests != ["/", "/train"]):
        raise RuntimeError("Unexpected tool result or extra page requests")
    print(f"MCP Inspector {VERSION} discovered {len(names)} tools and read the async result in two GETs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--prefix", type=Path, default=Path("target/host-inspector"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as site:
        site.requests = []
        thread = Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            check(args.binary, args.prefix, Path(temp), site)
        finally:
            site.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
