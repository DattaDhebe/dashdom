"""Check EventSource delivery before EOF on a single loopback response."""
import argparse
from contextlib import ExitStack, contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import engines

PAGE, STREAM = "/board.html", "/events"
HTML = b"""<!doctype html><meta charset=utf-8><title>Departures</title>
<output>pending</output><script>
const output = document.querySelector("output");
function finish(value) {
    output.textContent = JSON.stringify(value);
    output.id = "done";
}
try {
    const feed = new EventSource("/events");
    const log = [[EventSource.CONNECTING, EventSource.OPEN, EventSource.CLOSED], feed.readyState];
    function record(event) {
        log.push([event.type, event.data, event.lastEventId, feed.readyState,
                  typeof MessageEvent === "function" && event instanceof MessageEvent], event.origin);
    }
    feed.onopen = event => log.push([event.type, feed.readyState]);
    feed.addEventListener("station", record);
    feed.onmessage = event => {
        record(event);
        feed.close();
        log.push(feed.readyState);
        finish(log);
    };
    feed.onerror = () => { feed.close(); finish(["error"]); };
} catch (error) { finish(["unavailable"]); }
</script>"""

# The initial BOM precedes the only ID. Split a CRLF between data lines at
# an HTTP chunk boundary. Network delivery can coalesce transport packets.
CHUNKS = (
    b"\xef\xbb\xbfid: 147\r\nevent: station\r\ndata: North\r\n\r\ndata: Caf\xc3\xa9\r",
    b"\ndata: platform 2\r\n\r\n",
)
EXPECTED = {
    "constants": [0, 1, 2], "connecting": 0, "open": ["open", 1],
    "named": ["station", "North", "147", 1, True], "named_origin": "<origin>",
    "message": ["message", "Café\nplatform 2", "147", 1, True], "message_origin": "<origin>",
    "closed": 2,
}


class Trace:
    def __init__(self):
        self.lock = threading.Lock()
        self.paths = []
        self.sent = threading.Event()
        self.release = threading.Event()
        self.ended = threading.Event()
        self.expired = threading.Event()

    def accept(self, method, path):
        with self.lock:
            index = len(self.paths)
            if index >= 3:
                return False
            item = path if method == "GET" and path in (PAGE, STREAM) else "unexpected"
            self.paths.append(item)
            return index < 2 and item == (PAGE, STREAM)[index]


@contextmanager
def fixture():
    trace = Trace()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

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
            self.send_response(200)
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            if self.path == PAGE:
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(HTML)))
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; connect-src 'self'")
                self.end_headers()
                self.wfile.write(HTML)
                return
            try:
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for part in CHUNKS:
                    self.wfile.write(b"%x\r\n" % len(part) + part + b"\r\n")
                    self.wfile.flush()
                trace.sent.set()
                # No terminating chunk until the caller has already read the
                # answer. A stalled consumer must never turn EOF into a pass.
                if not trace.release.wait(20):
                    trace.expired.set()
                    self.wfile.write(b"0\r\n\r\n")
            except OSError:
                pass
            finally:
                trace.ended.set()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", trace
        finally:
            trace.release.set()
            server.shutdown()
            thread.join()


def native(binary, origin, enabled):
    args = [binary, "--allow-private-network", "--allow-origin", origin,
            "navigate", origin + PAGE, "--extract", "output"]
    args.extend(["--wait-for", "output#done", "--timeout-ms", "4000"] if enabled else ["--no-js"])
    data = json.loads(subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=15))
    if data["url"] != origin + PAGE:
        raise ValueError("Unexpected navigation")
    return [item["text"] for item in data["elements"]]


def reference(browser, origin, enabled):
    expected = [origin + PAGE] + ([origin + STREAM] if enabled else [])
    blocked = False

    def intercept(route):
        nonlocal blocked
        req = route.request
        if not blocked and expected and req.method == "GET" and req.url == expected[0]:
            expected.pop(0)
            route.continue_()
        else:
            blocked = True
            route.abort()

    with browser.new_context(java_script_enabled=enabled, service_workers="block",
                             accept_downloads=False) as context:
        context.route("**/*", intercept)
        page = context.new_page()
        page.set_default_timeout(4000)
        response = page.goto(origin + PAGE, wait_until="domcontentloaded", timeout=8000)
        if enabled:
            page.locator("output#done").wait_for(state="attached")
        texts = page.locator("output").all_text_contents()
        if response is None or response.status != 200 or page.url != origin + PAGE:
            raise ValueError("Unexpected navigation")
    if blocked or expected:
        raise ValueError("Unexpected requests")
    return texts


def compare(origin, enabled, texts, paths, held):
    if paths != ([PAGE, STREAM] if enabled else [PAGE]):
        return ["requests"]
    if not enabled:
        return [] if texts == ["pending"] else ["control"]
    if not held:
        return ["eof"]
    if len(texts) != 1 or len(texts[0]) > 1024:
        return ["output"]
    try:
        values = json.loads(texts[0])
    except ValueError:
        return ["output"]
    if not isinstance(values, list) or len(values) != len(EXPECTED):
        return ["output"]
    # Compare JSON values without allowing Python's True == 1 coercion.
    return [key for (key, value), actual in zip(EXPECTED.items(), values, strict=True)
            if json.dumps(actual) != json.dumps(origin if value == "<origin>" else value)]


def attempt(adapter, engine, enabled):
    if adapter is None:
        return dict(failed=["launch"], requests=[])
    held = False
    with fixture() as (origin, trace):
        try:
            texts = (native(adapter.executable, origin, enabled) if engine == "dashdom"
                     else reference(adapter.browser, origin, enabled))
            held = trace.sent.is_set() and not trace.ended.is_set() and not trace.expired.is_set()
            failed = compare(origin, enabled, texts, trace.paths, held)
        except subprocess.TimeoutExpired:
            failed = ["timeout"]
        except Exception as exc:
            failed = ["timeout" if type(exc).__name__ == "TimeoutError" else "adapter"]
    if trace.paths != ([PAGE, STREAM] if enabled else [PAGE]) and "requests" not in failed:
        failed.append("requests")
    if trace.expired.is_set() and "eof" not in failed:
        failed.append("eof")
    result = dict(failed=failed, requests=trace.paths)
    if enabled:
        result.update(delivered_before_eof=held and not failed, hold_expired=trace.expired.is_set())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", action="append", choices=("chrome", "edge", "firefox"))
    parser.add_argument("--chrome", type=Path)
    args = parser.parse_args()
    results = {}
    with ExitStack() as stack:
        for name, adapter in engines(args, stack).items():
            control = attempt(adapter, name, False)
            scripted = attempt(adapter, name, True)
            results[name] = dict(version=adapter.version if adapter else None, control=control,
                                 scripted=scripted, passed=not (control["failed"] or scripted["failed"]))
    with args.dashdom.open("rb") as binary:
        sha = hashlib.file_digest(binary, "sha256").hexdigest()
    passed = all(row["passed"] for row in results.values())
    digest = hashlib.sha256(b"\0".join((HTML, *CHUNKS))).hexdigest()
    print(json.dumps(dict(format="dashdom-local-event-stream-v1", public_corpus_credit=0,
                          fixture_sha256=digest, dashdom_sha256=sha, expected=EXPECTED,
                          engines=results, verified_by_all=passed if len(results) > 1 else None), indent=2))
    return int(not passed)


if __name__ == "__main__":
    sys.exit(main())
