"""Compare two text exchanges and a clean WebSocket close on one loopback connection."""
import argparse
import base64
from contextlib import ExitStack, contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dedicated_worker import PAGE, native
from run import engines

ROOM = "/room"
TARGET = ROOM + "?topic=departures"
HTML = b"""<!doctype html><meta charset=utf-8><title>Live departures</title>
<output>pending</output><script>
const output = document.querySelector("output");
function finish(value) {
    if (output.id === "done") return;
    output.textContent = JSON.stringify(value);
    output.id = "done";
}
try {
    const socket = new WebSocket("ws://" + location.host + "/room?topic=departures");
    const log = [[WebSocket.CONNECTING, WebSocket.OPEN, WebSocket.CLOSING, WebSocket.CLOSED],
                 socket.readyState];
    let received = 0;
    socket.onopen = event => {
        log.push([event.type, socket.readyState]);
        socket.send("board");
    };
    socket.onmessage = event => {
        if (++received === 1) {
            log.push([event.type, event.data, socket.readyState]);
            socket.send("next");
        } else {
            log.push([event.type, event.data]);
        }
    };
    socket.onerror = () => finish(["error"]);
    socket.onclose = event => {
        log.push([event.type, socket.readyState, event.code, event.reason, event.wasClean]);
        finish(log);
    };
} catch (error) { finish(["unavailable"]); }
</script>"""

EXCHANGES = (("board", "Café Central 08:12"), ("next", "東京 08:47"))
CLOSE = b"\x03\xe8complete"
# Only the first message is guaranteed to arrive while OPEN. The second
# can share a packet with the close frame and is checked for order and text.
EXPECTED = {
    "constants": [0, 1, 2, 3], "connecting": 0, "open": ["open", 1],
    "first": ["message", "Café Central 08:12", 1], "second": ["message", "東京 08:47"],
    "closed": ["close", 3, 1000, "complete", True],
}


def accept_key(headers, origin):
    def one(name):
        values = headers.get_all(name, [])
        if len(values) != 1:
            raise ValueError("Missing or ambiguous upgrade header")
        return values[0]

    tokens = {token.strip().lower() for token in one("Connection").split(",")}
    if (one("Origin") != origin or one("Host") != origin.removeprefix("http://")
            or "upgrade" not in tokens or one("Upgrade").lower() != "websocket"
            or one("Sec-WebSocket-Version") != "13"
            or any(name in headers for name in ("Cookie", "Authorization", "Sec-WebSocket-Protocol"))):
        raise ValueError("Unexpected upgrade")
    key = one("Sec-WebSocket-Key").encode("ascii")
    if len(base64.b64decode(key, validate=True)) != 16:
        raise ValueError("Invalid upgrade key")
    # RFC 6455 handshake. The server does not negotiate extensions.
    value = key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
    return base64.b64encode(hashlib.sha1(value, usedforsecurity=False).digest()).decode("ascii")


def read_frame(source, opcode):
    """This fixture accepts only complete, masked client frames of at most 125 bytes."""
    header = source.read(2)
    if len(header) != 2 or header[0] != 0x80 | opcode or not 128 <= header[1] <= 253:
        raise ValueError("Unexpected frame")
    size = header[1] & 127
    mask, payload = source.read(4), source.read(size)
    if len(mask) != 4 or len(payload) != size:
        raise ValueError("Incomplete frame")
    return bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))


def exchange(source, sink):
    for query, reply in EXCHANGES:
        if read_frame(source, 1) != query.encode():
            raise ValueError("Unexpected message")
        data = reply.encode()
        sink.write(bytes((0x81, len(data))) + data)
        sink.flush()
    sink.write(bytes((0x88, len(CLOSE))) + CLOSE)
    sink.flush()
    # A close response can omit its body or the optional reason.
    if read_frame(source, 8) not in (b"", CLOSE[:2], CLOSE):
        raise ValueError("Unexpected close response")


class Trace:
    def __init__(self, enabled):
        self.expected = [PAGE, ROOM] if enabled else [PAGE]
        self.requests = []
        self.lock = threading.Lock()
        self.handshake = self.acknowledged = False
        self.done = threading.Event()

    def accept(self, method, path):
        item = {PAGE: PAGE, TARGET: ROOM}.get(path, "unexpected") if method == "GET" else "unexpected"
        with self.lock:
            if len(self.requests) <= len(self.expected):
                self.requests.append(item)
            return self.requests == self.expected[:len(self.requests)]


@contextmanager
def fixture(enabled):
    trace = Trace(enabled)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 4

        def log_message(self, *_):
            pass

        def parse_request(self):
            if not super().parse_request():
                return False
            if not trace.accept(self.command, self.path):
                self.send_error(404)
                return False
            return True

        def do_GET(self):
            self.close_connection = True
            if self.path == PAGE:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(HTML)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy",
                                 f"default-src 'none'; script-src 'unsafe-inline'; connect-src 'self' ws://{host}")
                self.end_headers()
                self.wfile.write(HTML)
                return
            try:
                try:
                    key = accept_key(self.headers, origin)
                except ValueError:
                    self.send_error(400)
                    return
                self.send_response_only(101, "Switching Protocols")
                self.send_header("Upgrade", "websocket")
                self.send_header("Connection", "Upgrade")
                self.send_header("Sec-WebSocket-Accept", key)
                self.end_headers()
                trace.handshake = True
                exchange(self.rfile, self.wfile)
                trace.acknowledged = True
            except (OSError, ValueError):
                pass
            finally:
                trace.done.set()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        origin = "http://" + host
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield origin, trace
        finally:
            server.shutdown()
            thread.join()


def reference(browser, origin, enabled):
    blocked = False

    def intercept(route):
        nonlocal blocked
        req = route.request
        if req.method == "GET" and req.url == origin + PAGE and req.resource_type == "document":
            route.continue_()
        else:
            blocked = True
            route.abort()

    with browser.new_context(java_script_enabled=enabled, service_workers="block",
                             accept_downloads=False) as context:
        # Leave the real WebSocket handshake to the browser. A WebSocket
        # route mock would substitute its own connection and Origin header.
        context.route("**/*", intercept)
        page = context.new_page()
        page.set_default_timeout(4000)
        response = page.goto(origin + PAGE, wait_until="domcontentloaded", timeout=8000)
        if enabled:
            page.locator("output#done").wait_for(state="attached")
        texts = page.locator("output").all_text_contents()
        if response is None or response.status != 200 or page.url != origin + PAGE:
            raise ValueError("Unexpected navigation")
    if blocked:
        raise ValueError("Unexpected request")
    return texts


def compare(enabled, texts, trace):
    if trace.requests != trace.expected:
        return ["requests"]
    if not enabled:
        return [] if texts == ["pending"] else ["control"]
    if not trace.handshake:
        return ["handshake"]
    if not trace.acknowledged:
        return ["exchange"]
    if len(texts) != 1 or not isinstance(texts[0], str) or len(texts[0]) > 1024:
        return ["output"]
    try:
        values = json.loads(texts[0])
    except ValueError:
        return ["output"]
    if not isinstance(values, list) or len(values) != len(EXPECTED):
        return ["output"]
    return [key for (key, expected), actual in zip(EXPECTED.items(), values, strict=True)
            if json.dumps(actual) != json.dumps(expected)]


def attempt(adapter, name, enabled):
    if adapter is None:
        return dict(failed=["launch"], requests=[])
    failed = []
    with fixture(enabled) as (origin, trace):
        try:
            texts = (native(adapter.executable, origin, enabled) if name == "dashdom"
                     else reference(adapter.browser, origin, enabled))
        except Exception as error:
            timeout = isinstance(error, subprocess.TimeoutExpired) or type(error).__name__ == "TimeoutError"
            failed = ["timeout" if timeout else "adapter"]
        if ROOM in trace.requests:
            trace.done.wait(1)
    if not failed:
        failed = compare(enabled, texts, trace)
    result = dict(failed=failed, requests=trace.requests)
    if enabled:
        result.update(handshake=trace.handshake, close_ack=trace.acknowledged)
    return result


def run(args):
    with args.dashdom.open("rb") as binary:
        sha = hashlib.file_digest(binary, "sha256").hexdigest()
    results = {}
    with ExitStack() as stack:
        for name, adapter in engines(args, stack).items():
            control, scripted = attempt(adapter, name, False), attempt(adapter, name, True)
            results[name] = dict(version=adapter.version if adapter else None, control=control,
                                 scripted=scripted, passed=not (control["failed"] or scripted["failed"]))
    passed = all(row["passed"] for row in results.values())
    digest = hashlib.sha256(b"\0".join((HTML, TARGET.encode(), json.dumps(EXCHANGES).encode(), CLOSE)))
    return dict(format="dashdom-local-web-socket-v1", public_corpus_credit=0,
                fixture_sha256=digest.hexdigest(), dashdom_sha256=sha, expected=EXPECTED,
                engines=results, verified_by_all=passed if len(results) > 1 else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", action="append", choices=("chrome", "edge", "firefox"))
    parser.add_argument("--chrome", type=Path)
    report = run(parser.parse_args())
    print(json.dumps(report, indent=2))
    return int(not all(row["passed"] for row in report["engines"].values()))


if __name__ == "__main__":
    sys.exit(main())
