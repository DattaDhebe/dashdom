"""Compare one local classic worker with scripting disabled and enabled."""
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

PAGE, SCRIPT = "/board.html", "/worker.js"
HTML = b"""<!doctype html><meta charset=utf-8><title>Route planner</title>
<output>pending</output><script>
const output = document.querySelector("output");
function finish(value) {
    output.textContent = JSON.stringify(value);
    output.id = "done";
}
try {
    const worker = new Worker("/worker.js", {name:"schedule"});
    const replies = [];
    function send(query) {
        worker.postMessage(query);
        query.route.stops[0] = "changed on page";
    }
    worker.onerror = () => { worker.terminate(); finish(["error"]); };
    worker.onmessage = event => {
        replies.push(event.data);
        if (replies.length === 2) {
            send({route:{stops:["East", "South"]}, platform:null, express:false});
        } else if (replies.length === 3) {
            worker.terminate();
            finish([...replies[0], replies[1], replies[2]]);
        }
    };
    // Queue the first query without waiting for the worker's ready message.
    send({route:{stops:["North", "West"]}, platform:4, express:true});
} catch (error) { finish(["unavailable"]); }
</script>"""

WORKER = b"""let sequence = 0;
self.onmessage = event => {
    const query = event.data;
    Promise.resolve().then(() => {
        self.postMessage([++sequence, query]);
        query.route.stops[1] = "changed in worker";
    });
};
self.postMessage(["ready", self.name, self.location.pathname, typeof document, self === globalThis]);
"""
EXPECTED = {
    "startup": "ready", "name": "schedule", "pathname": SCRIPT,
    "document_type": "undefined", "worker_global": True,
    "queued_reply": [1, {"route": {"stops": ["North", "West"]}, "platform": 4, "express": True}],
    "followup_reply": [2, {"route": {"stops": ["East", "South"]}, "platform": None, "express": False}],
}


def paths(enabled):
    return [PAGE, SCRIPT] if enabled else [PAGE]


@contextmanager
def fixture(enabled):
    trace, lock = [], threading.Lock()
    expected = paths(enabled)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def parse_request(self):
            if not super().parse_request():
                return False
            path = self.path if self.command == "GET" and self.path in expected else "unexpected"
            with lock:
                if len(trace) <= len(expected):
                    trace.append(path)
                if trace == expected[:len(trace)]:
                    return True
            self.send_error(404)
            return False

        def do_GET(self):
            page = self.path == PAGE
            body = HTML if page else WORKER
            policy = "default-src 'none'"
            if page:
                policy += "; script-src 'self' 'unsafe-inline'; worker-src 'self'"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8" if page else "text/javascript")
            self.send_header("Content-Security-Policy", policy)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", trace
        finally:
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
    remaining = [origin + path for path in paths(enabled)]
    blocked = False

    def intercept(route):
        nonlocal blocked
        req = route.request
        if not blocked and remaining and req.method == "GET" and req.url == remaining[0]:
            remaining.pop(0)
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
    # The server trace independently checks both GETs, including worker
    # requests that an engine does not expose to the page route handler.
    if blocked:
        raise ValueError("Unexpected request")
    return texts


def compare(enabled, texts, trace):
    if trace != paths(enabled):
        return ["requests"]
    if not enabled:
        return [] if texts == ["pending"] else ["control"]
    if len(texts) != 1 or not isinstance(texts[0], str) or len(texts[0]) > 1024:
        return ["output"]
    try:
        values = json.loads(texts[0])
    except ValueError:
        return ["output"]
    if not isinstance(values, list) or len(values) != len(EXPECTED):
        return ["output"]
    # JSON types matter, object property order does not.
    return [key for (key, expected), actual in zip(EXPECTED.items(), values, strict=True)
            if json.dumps(expected, sort_keys=True) != json.dumps(actual, sort_keys=True)]


def attempt(adapter, engine, enabled):
    if adapter is None:
        return dict(failed=["launch"], requests=[])
    with fixture(enabled) as (origin, trace):
        try:
            texts = (native(adapter.executable, origin, enabled) if engine == "dashdom"
                     else reference(adapter.browser, origin, enabled))
        except Exception as error:
            timeout = isinstance(error, subprocess.TimeoutExpired) or type(error).__name__ == "TimeoutError"
            return dict(failed=["timeout" if timeout else "adapter"], requests=trace)
    return dict(failed=compare(enabled, texts, trace), requests=trace)


def run(args):
    with args.dashdom.open("rb") as binary:
        sha = hashlib.file_digest(binary, "sha256").hexdigest()
    results = {}
    with ExitStack() as stack:
        for name, adapter in engines(args, stack).items():
            control = attempt(adapter, name, False)
            scripted = attempt(adapter, name, True)
            results[name] = dict(version=adapter.version if adapter else None, control=control,
                                 scripted=scripted, passed=not (control["failed"] or scripted["failed"]))
    passed = all(row["passed"] for row in results.values())
    return dict(format="dashdom-local-dedicated-worker-v1", public_corpus_credit=0,
                fixture_sha256=hashlib.sha256(HTML + b"\0" + WORKER).hexdigest(),
                dashdom_sha256=sha, expected=EXPECTED, engines=results,
                verified_by_all=passed if len(results) > 1 else None)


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
