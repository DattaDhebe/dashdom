"""Verify ten simultaneous, independent DashDOM MCP sessions on one loopback origin."""

import argparse
from datetime import datetime, timezone
from hashlib import file_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import platform
from queue import Empty
import subprocess
import sys
from threading import Barrier, BrokenBarrierError, Lock, Thread
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp_client import Worker

SESSIONS = tuple(f"tab-{i:02}" for i in range(10))
PHASES = ("open", "interact", "revisit", "close", "reopen", "release")
STATE = """[document.cookie, localStorage.getItem('owner'),
           sessionStorage.getItem('owner')].join('|')"""


class Site(ThreadingHTTPServer):
    request_queue_size = 2 * len(SESSIONS)

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.barrier = Barrier(len(SESSIONS), timeout=10)
        self.lock = Lock()
        self.seen = set()
        self.requests = 0
        self.pending = self.peak = 0

    def fixture(self, path, cookie):
        with self.lock:
            self.requests += 1
        route, _, session = path.removeprefix("/").partition("/")
        if session not in SESSIONS or route not in ("open", "revisit", "reopen"):
            return None
        expected_cookie = f"owner={session}" if route == "revisit" else ""
        with self.lock:
            if cookie != expected_cookie or path in self.seen:
                return None
            self.seen.add(path)
        if route != "open":
            return "", f"<output></output><script>document.querySelector('output').textContent={STATE}</script>"

        # No initial response can finish until all ten distinct requests
        # have arrived. Queuing ten JSON-RPC messages alone proves nothing.
        with self.lock:
            self.pending += 1
            self.peak = max(self.peak, self.pending)
        try:
            self.barrier.wait()
        except BrokenBarrierError:
            return None
        finally:
            with self.lock:
                self.pending -= 1
        return f"owner={session}; Path=/", f"""
            <button aria-label="Read"></button><output></output>
            <script>
            const owner = "{session}";
            localStorage.setItem("owner", owner);
            sessionStorage.setItem("owner", owner);
            history.replaceState({{owner}}, "", location.href);
            document.querySelector("button").onclick = () => {{
                document.querySelector("output").textContent =
                    {STATE} + "|" + history.state.owner + "|" + owner;
            }};
            </script>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        response = self.server.fixture(self.path, self.headers.get("Cookie", ""))
        if response is None:
            self.send_error(409)
            return
        cookie, html = response
        body = ("<!doctype html><body>" + html).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)


def batch(worker, tool, arguments):
    # Write every request before reading any results. A reply belongs to its
    # JSON-RPC ID even when the server completes calls in a different order.
    pending = {}
    for session in SESSIONS:
        worker.serial += 1
        pending[worker.serial] = session
        params = {"name": tool, "arguments": dict(session_id=session, **arguments(session))}
        worker.send("tools/call", params, id=worker.serial)
    deadline = time.monotonic() + 35
    while pending:
        try:
            raw = worker.replies.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise TimeoutError from None
        if not raw:
            raise EOFError
        reply = json.loads(raw)
        if reply.get("jsonrpc") != "2.0":
            raise ValueError("Invalid JSON-RPC version")
        if "id" not in reply and reply.get("method", "").startswith("notifications/"):
            continue
        key = reply.get("id")
        if type(key) is not int or key not in pending:
            raise ValueError("Unknown or duplicate reply")
        session = pending.pop(key)
        result = reply.get("result", {})
        if "error" in reply or result.get("isError"):
            raise RuntimeError("MCP call failed")
        yield session, result["structuredContent"]


def verify(worker, site, report):
    for phase in PHASES:
        report["phase"] = phase
        if phase == "interact":
            replies = batch(worker, "dashdom_click", lambda _: {"target": {"role": "button", "name": "Read"}})
        elif phase in ("close", "release"):
            replies = batch(worker, "dashdom_close_session", lambda _: {})
        else:
            replies = batch(worker, "dashdom_navigate", lambda s: {"url": f"{site.origin}/{phase}/{s}"})
        for session, result in replies:
            state = f"owner={session}|{session}|{session}"
            if phase in ("close", "release"):
                correct = result.get("closed") is True and result.get("session_id") == session
            else:
                route = "open" if phase == "interact" else phase
                expected = {"open": "", "interact": f"{state}|{session}|{session}",
                            "revisit": state, "reopen": "||"}[phase]
                correct = (result.get("url") == f"{site.origin}/{route}/{session}"
                           and result.get("status") == 200 and result.get("text") == expected)
            if not correct:
                report["failed_session"] = session
                raise ValueError("Unexpected session state")
            report["checks"][phase] += 1
    if site.peak != len(SESSIONS) or site.requests != len(site.seen) or len(site.seen) != 3 * len(SESSIONS):
        raise ValueError("Incomplete site coverage")


def run(binary):
    report = {"schema": "dashdom-sessions-v1", "status": "failed", "phase": "start",
              "started_utc": datetime.now(timezone.utc).isoformat(),
              "system": platform.system(), "architecture": platform.machine(),
              "processes": 1, "sessions": len(SESSIONS), "origin": "loopback",
              "checks": dict.fromkeys(PHASES, 0)}
    try:
        binary = binary.resolve(strict=True)
        with binary.open("rb") as stream:
            report["executable_sha256"] = file_digest(stream, "sha256").hexdigest()
        with Site() as site:
            thread = Thread(target=site.serve_forever, daemon=True)
            thread.start()
            try:
                worker = Worker("dashdom", binary, subprocess.DEVNULL)
                try:
                    worker.deadline = time.perf_counter_ns() + 60_000_000_000
                    report["version"] = worker.handshake()["server"]["version"]
                    verify(worker, site, report)
                finally:
                    site.barrier.abort()
                    report["clean_exit"] = worker.close()
            finally:
                site.shutdown()
                thread.join()
                report["peak_pending_initial_requests"] = site.peak
                report["requests"] = site.requests
                report["verified_requests"] = len(site.seen)
        if not report["clean_exit"]:
            report["phase"] = "shutdown"
            raise RuntimeError("Unclean exit")
    except Exception as error:
        report["reason"] = type(error).__name__
    else:
        report.update(status="passed", phase="complete")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    result = run(parser.parse_args().dashdom)
    print(json.dumps(result, indent=2))
    sys.exit(int(result["status"] != "passed"))
