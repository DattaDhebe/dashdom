"""Check real Angular and Next.js builds, lazy route chunks and history traversal."""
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
sys.path.insert(0, str(ROOT / "scripts"))
from mcp_client import Worker
import spa_events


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
        paths = {"/": app / "index.html"}
        for path in (app / "output").glob("*.js"):
            paths["/" + path.name] = path
    else:
        app = BUILD / "next-app" / "out"
        paths = {"/": app / "index.html"}
        for path in (app / "_next" / "static").rglob("*"):
            if path.is_file() and path.suffix in {".js", ".css", ".json"}:
                paths["/" + path.relative_to(app).as_posix()] = path
    types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json"}
    return {route: (types[path.suffix], path.read_bytes()) for route, path in paths.items()}


def expected_controls(title):
    if title == "Departures for G24":
        return ["Platform 9 at 10:25"]
    return ["Take G24"] + (["View timetable"] if title == "Train G24" else [])


def check(binary, url, stage, steps, verify_step):
    client = Worker("dashdom", binary, sys.stderr)
    try:
        client.deadline = perf_counter_ns() + 60_000_000_000
        client.handshake()
        stage[0] = "navigate"
        client.call("dashdom_navigate", url=url)
        for action, target, title in steps:
            stage[0] = action or "mount"
            if action in ("back", "forward"):
                client.call("dashdom_go_" + action)
            elif action:
                client.call("dashdom_click", target={"role": "button", "name": action})
            client.call("dashdom_wait", selector="h1", text=title, timeout_ms=5000)
            result = client.call("dashdom_extract", selector="h1, button, main p, train-app p", text_only=True)
            if result["url"] != target or result["texts"] != [title, *expected_controls(title)]:
                raise RuntimeError(f"expected {target} and {title}, received {result}")
            verify_step(None, action, title)
            if action:
                stage[0] = "click propagation and recovery"
                spa_events.check_trace(client)
    finally:
        clean = client.close()
    if not clean:
        raise RuntimeError("unclean MCP shutdown")


def run(name, args):
    routes = assets(name)
    spa_events.instrument(routes)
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
            selected = url + "?train=G24"
            timetable = url + "timetable?train=G24"
            steps = [
                (None, url, "Choose a train"),
                ("Take G24", selected, "Train G24"),
                ("View timetable", timetable, "Departures for G24"),
                ("back", selected, "Train G24"),
                ("back", url, "Choose a train"),
                ("forward", selected, "Train G24"),
                ("forward", timetable, "Departures for G24"),
            ]

            def verify_step(page, action, title):
                chunks = [p for p in requests if "/timetable-" in p and p.endswith(".js")]
                expected = 0 if action in (None, "Take G24") else 1
                if len(chunks) != expected or "/timetable" in requests:
                    raise RuntimeError(f"expected {expected} lazy route GETs without reload, got {requests}")
                if page and page.locator("button, main p, train-app p").all_text_contents() != expected_controls(title):
                    raise RuntimeError(f"unexpected route content after {action}")

            spa_events.reference(args, name, url, requests, steps, verify_step)
            check(args.binary.resolve(strict=True), url, stage, steps, verify_step)
            spa_events.verify_requests(requests)
            print(f"{name}: DashDOM passed mount, click propagation, lazy import recovery, "
                  f"route chunk, Back and Forward ({len(requests)} GETs).")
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
    spa_events.add_reference_flags(parser)
    args = parser.parse_args()
    names = [args.framework] if args.framework else ["angular", "next"]
    if args.build:
        build(names)
    success = [run(name, args) for name in names]
    return 0 if all(success) else 1


if __name__ == "__main__":
    sys.exit(main())
