"""Loopback-only, stateless read bridge for a trusted local DashDOM binary."""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
from urllib.parse import urlsplit

HOST = "127.0.0.1"
TOKEN = "DASHDOM_API_TOKEN"
MAX_BODY = 8192


def command(binary, data):
    if type(data) is not dict or data.keys() - {"url", "format", "no_js", "idle_ms"}:
        raise ValueError
    url = data.get("url")
    if not isinstance(url, str) or not url.isprintable() or len(url.encode()) > 4096:
        raise ValueError
    parsed = urlsplit(url)
    if (url != url.strip() or parsed.scheme not in ("http", "https")
            or not parsed.hostname or parsed.username is not None):
        raise ValueError
    fmt = data.get("format", "json")
    no_js = data.get("no_js", False)
    if fmt not in ("json", "overview", "markdown") or type(no_js) is not bool:
        raise ValueError
    argv = [binary, "navigate", url]
    if fmt != "json":
        argv.append("--" + fmt)
    if no_js:
        argv.append("--no-js")
    if "idle_ms" in data:
        delay = data["idle_ms"]
        if type(delay) is not int or not 1 <= delay <= 5000:
            raise ValueError
        argv.extend(["--idle-ms", str(delay), "--timeout-ms", "10000"])
    return argv, fmt


class ReadHandler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *_):
        # Never log request paths, headers or CLI output.
        pass

    def reply(self, status, body, media="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", media + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        self.reply(code, json.dumps({"error": self.responses[code][0]}).encode())

    def do_POST(self):
        headers = self.headers
        expected = f"{HOST}:{self.server.server_port}"
        if (headers.get_all("Host") != [expected] or "Origin" in headers
                or "Referer" in headers or any(k.lower().startswith("sec-fetch-") for k in headers)):
            return self.send_error(403)
        if self.path != "/v1/read":
            return self.send_error(404)
        auth = headers.get_all("Authorization", [])
        if len(auth) != 1 or not hmac.compare_digest(auth[0].encode(), self.server.bearer):
            return self.send_error(401)
        if ("Transfer-Encoding" in headers or "Content-Encoding" in headers
                or len(headers.get_all("Content-Type", [])) != 1
                or headers.get_content_type() != "application/json"):
            return self.send_error(415)
        lengths = headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
            return self.send_error(411)
        if len(lengths[0]) > 4 or int(lengths[0]) > MAX_BODY:
            return self.send_error(413)
        size = int(lengths[0])
        try:
            body = self.rfile.read(size)
            if len(body) != size:
                return self.send_error(400)
            argv, fmt = command(self.server.binary, json.loads(body.decode()))
        except (ValueError, RecursionError):
            return self.send_error(400)
        try:
            result = subprocess.run(
                argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=45, check=True, shell=False,
                env={k: v for k, v in os.environ.items() if k.upper() != TOKEN},
            )
            output = result.stdout.decode()
            if fmt != "markdown" and type(json.loads(output)) is not dict:
                return self.send_error(502)
        except subprocess.TimeoutExpired:
            return self.send_error(504)
        except (OSError, subprocess.CalledProcessError, ValueError, RecursionError):
            return self.send_error(502)
        self.reply(200, result.stdout, "text/markdown" if fmt == "markdown" else "application/json")


class LocalServer(ThreadingHTTPServer):
    # Acquire before starting threads, so slow request bodies count too.
    daemon_threads = False

    def __init__(self, port, binary, token):
        self.binary = binary
        self.bearer = ("Bearer " + token).encode()
        self.slots = threading.BoundedSemaphore(4)
        super().__init__((HOST, port), ReadHandler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            request.settimeout(1)
            request.sendall(b"HTTP/1.0 503 Busy\r\nContent-Length: 0\r\n\r\n")
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="dashdom", help="Trusted DashDOM native executable")
    parser.add_argument("--port", type=int, default=8797)
    args = parser.parse_args()
    token = os.environ.get(TOKEN, "")
    if not (32 <= len(token) <= 256 and token.isascii() and token.isprintable() and " " not in token):
        parser.error(f"Set {TOKEN} to a random secret of 32–256 visible ASCII characters")
    if not 1 <= args.port <= 65535:
        parser.error("Expected a port between 1 and 65535")
    binary = shutil.which(args.binary)
    if not binary or (os.name == "nt" and Path(binary).suffix.lower() != ".exe"):
        parser.error("Supply the installed native DashDOM executable with --binary")
    with LocalServer(args.port, str(Path(binary).resolve()), token) as server:
        print(f"Listening on http://{HOST}:{server.server_port}/v1/read", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
