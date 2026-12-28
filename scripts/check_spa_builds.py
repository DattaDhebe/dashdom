"""Mount compiled Angular and Next.js client fixtures and check one in-page navigation."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Thread
from time import perf_counter_ns
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "target" / "spa-builds"
sys.path.insert(0, str(ROOT / "benchmarks"))
from mcp_client import Worker


def build(names):
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise RuntimeError("npm is required for --build")
    shutil.copytree(ROOT / "tests" / "spa", BUILD, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("node_modules", ".next", "out", "build", "output"))
    env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1"}
    subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                   cwd=BUILD, env=env, check=True)
    for name in names:
        subprocess.run([npm, "--ignore-scripts", "run", name], cwd=BUILD, env=env, check=True)


def assets(name):
    if name == "angular":
        app = BUILD / "angular"
        paths = {"/": app / "index.html", "/app.js": app / "output" / "app.js"}
    else:
        app = BUILD / "next-app" / "out"
        paths = {"/": app / "index.html"}
        for path in (app / "_next" / "static").rglob("*"):
            if path.is_file() and path.suffix in {".js", ".css", ".json"}:
                paths["/" + path.relative_to(app).as_posix()] = path
    types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json"}
    return {route: (types[path.suffix], path.read_bytes()) for route, path in paths.items()}


def check(binary, url, stage):
    client = Worker("dashdom", binary, sys.stderr)
    try:
        client.deadline = perf_counter_ns() + 60_000_000_000
        client.handshake()
        stage[0] = "navigate"
        client.call("dashdom_navigate", url=url)
        for title, target in (("Choose a train", url), ("Train G24", url + "?train=G24")):
            stage[0] = "mount" if target == url else "update"
            client.call("dashdom_wait", selector="h1", text=title, timeout_ms=5000)
            result = client.call("dashdom_extract", selector="h1, button", text_only=True)
            if result["url"] != target or result["texts"] != [title, "Take G24"]:
                raise RuntimeError(f"expected {target} and {title}, received {result}")
            if target == url:
                stage[0] = "click"
                client.call("dashdom_click", target={"role": "button", "name": "Take G24"})
    finally:
        clean = client.close()
    if not clean:
        raise RuntimeError("unclean MCP shutdown")


def reference(url):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="msedge", headless=True, chromium_sandbox=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(8000)
            page.goto(url)
            page.get_by_role("heading", name="Choose a train", exact=True).wait_for()
            if page.url != url:
                raise RuntimeError(f"unexpected initial URL {page.url}")
            page.get_by_role("button", name="Take G24", exact=True).click()
            page.get_by_role("heading", name="Train G24", exact=True).wait_for()
            if page.url != url + "?train=G24":
                raise RuntimeError(f"unexpected final URL {page.url}")
            print(f"Edge {browser.version} passed mount, click and route.")
        finally:
            browser.close()


def run(name, args):
    routes = assets(name)
    requests = []

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            requests.append(path)
            if path not in routes:
                return self.send_error(404)
            mime, body = routes[path]
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/"
        stage = ["startup"]
        try:
            if args.edge:
                reference(url)
                requests.clear()
            check(args.binary.resolve(strict=True), url, stage)
            if requests.count("/") != 1:
                raise RuntimeError("expected a single document load")
            print(f"{name}: DashDOM passed mount, click and route ({len(requests)} GETs).")
            return True
        except (RuntimeError, TimeoutError, ValueError, KeyError) as error:
            print(f"{name}: failed at {stage[0]} after {len(requests)} GETs: {error}", file=sys.stderr)
            return False
        finally:
            server.shutdown()
            thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--framework", choices=["angular", "next"])
    parser.add_argument("--build", action="store_true", help="Install locked dependencies and compile into target/spa-builds")
    parser.add_argument("--edge", action="store_true", help="Also check in installed Edge using Python Playwright")
    args = parser.parse_args()
    names = [args.framework] if args.framework else ["angular", "next"]
    if args.build:
        build(names)
    success = [run(name, args) for name in names]
    return 0 if all(success) else 1


if __name__ == "__main__":
    sys.exit(main())
