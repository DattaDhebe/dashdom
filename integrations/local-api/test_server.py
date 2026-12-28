"""Exercise the real HTTP parser with in-memory requests and a fake process."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server


class Socket:
    def __init__(self, data):
        self.data = data
        self.reply = bytearray()

    def makefile(self, *_):
        return io.BytesIO(self.data)

    def sendall(self, data):
        self.reply.extend(data)

    def settimeout(self, _):
        pass


SECRET = "x" * 40
URL = "https://example.org/page?name=one&lang=fr"


def request(data=None, *, path="/v1/read", method="POST", host="127.0.0.1:8797",
            token=SECRET, extra="", raw=None, mime="application/json"):
    body = raw if raw is not None else json.dumps({"url": URL} if data is None else data).encode()
    headers = (f"{method} {path} HTTP/1.1\r\nHost: {host}\r\n"
               f"Authorization: Bearer {token}\r\nContent-Type: {mime}\r\n"
               f"Content-Length: {len(body)}\r\n{extra}\r\n")
    sock = Socket(headers.encode() + body)
    site = SimpleNamespace(binary="/opt/dashdom", server_port=8797, bearer=("Bearer " + SECRET).encode())
    server.ReadHandler(sock, (server.HOST, 40000), site)
    return bytes(sock.reply)


class ReadTests(TestCase):
    @patch("server.LocalServer")
    def test_requires_operator_secret_before_binding(self, bind):
        with patch.dict(os.environ, {server.TOKEN: ""}), patch.object(sys, "argv", ["server.py"]), \
                patch.object(sys, "stderr", io.StringIO()), self.assertRaises(SystemExit):
            server.main()
        bind.assert_not_called()

    @patch("server.ThreadingHTTPServer.__init__", return_value=None)
    def test_bounds_connections_before_dispatch(self, bind):
        site = server.LocalServer(8797, "dashdom", SECRET)
        bind.assert_called_once_with(("127.0.0.1", 8797), server.ReadHandler)
        for _ in range(4):
            self.assertTrue(site.slots.acquire(blocking=False))
        sock = Socket(b"")
        site.shutdown_request = Mock()
        site.process_request(sock, ("127.0.0.1", 40000))
        self.assertIn(b"503 Busy", sock.reply)
        site.shutdown_request.assert_called_once_with(sock)

    @patch.dict(os.environ, {server.TOKEN: SECRET})
    @patch("server.subprocess.run")
    def test_formats_and_options(self, run):
        for fmt in ["json", "overview", "markdown"]:
            output = b"# Guide" if fmt == "markdown" else b'{"title":"Guide"}'
            run.return_value.stdout = output
            opts = {} if fmt == "json" else {"format": fmt, "no_js": True, "idle_ms": 5000}
            response = request({"url": URL, **opts})
            self.assertIn(b"200 OK", response)
            self.assertIn(b"text/markdown" if fmt == "markdown" else b"application/json", response)
            self.assertTrue(response.endswith(output))
            args, kwargs = run.call_args
            argv = ["/opt/dashdom", "navigate", URL]
            if opts:
                argv += ["--" + fmt, "--no-js", "--idle-ms", "5000", "--timeout-ms", "10000"]
            self.assertEqual(args[0], argv)
            self.assertFalse(kwargs["shell"])
            self.assertEqual(kwargs["timeout"], 45)
            self.assertNotIn(server.TOKEN, kwargs["env"])

    @patch("server.subprocess.run")
    def test_rejects_requests_before_spawning(self, run):
        for fields, status in [
            ({"host": "different.example:8797"}, 403),
            ({"extra": "Host: 127.0.0.1:8797\r\n"}, 403),
            ({"extra": "Origin: null\r\n"}, 403),
            ({"extra": "Sec-Fetch-Site: cross-site\r\n"}, 403),
            ({"token": "wrong"}, 401),
            ({"extra": "Authorization: Bearer extra\r\n"}, 401),
            ({"method": "GET"}, 501), ({"path": "/v1/write"}, 404),
            ({"extra": "Content-Length: 100\r\n"}, 411),
            ({"extra": "Transfer-Encoding: chunked\r\n"}, 415),
            ({"mime": "text/plain"}, 415), ({"raw": b"{"}, 400),
            ({"raw": b"x" * (server.MAX_BODY + 1)}, 413),
        ]:
            self.assertIn(f" {status} ".encode(), request(**fields))
        for data in [
            [], {"url": "--allow-private-network"}, {"url": "file:///tmp/example"},
            {"url": "https://name@example.org"}, {"url": URL, "private": True},
            {"url": URL, "idle_ms": True}, {"url": URL, "idle_ms": 5001},
            {"url": URL, "format": "other"}, {"url": URL, "no_js": "true"},
        ]:
            self.assertIn(b" 400 ", request(data))
        run.assert_not_called()

    @patch("server.subprocess.run")
    def test_errors_are_redacted(self, run):
        for exc, status in [(subprocess.TimeoutExpired(URL, 45), 504),
                            (subprocess.CalledProcessError(1, URL), 502)]:
            run.side_effect = exc
            response = request()
            self.assertIn(f" {status} ".encode(), response)
            self.assertNotIn(URL.encode(), response)
            self.assertNotIn(SECRET.encode(), response)


if __name__ == "__main__":
    main()
