"""Compare import.meta.resolve against fixed answers on one loopback module graph."""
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

PAGE, ENTRY, FINAL = "/app/index.html", "/entry.js", "/pkg/nested/main.js"
HTML = b"""<!doctype html><meta charset=utf-8><title>Module resolution</title>
<script type="importmap">
{"imports":{"entry":"/entry.js","theme":"/default.js","icons/":"/icons/","icons/ui/":"./widgets/"},
 "scopes":{"/pkg/":{"theme":"/parent.js","shared":"./shared.js"},
           "/pkg/nested/":{"theme":"/nested.js"}}}
</script>
<output>pending</output>
<script type="module">
import {moduleURL, detached} from "entry";
const output = document.querySelector("output");
const resolve = import.meta.resolve;
try {
    let missing = "did not throw";
    try { resolve("missing-package"); } catch (e) { missing = e.name; }
    output.textContent = JSON.stringify([
        import.meta.url, import.meta.resolve("theme"), resolve("entry"),
        resolve("./peer.js"), resolve("icons/ui/menu.js"), missing,
        moduleURL, detached("theme"), detached("shared"),
        detached("icons/star.svg"), detached("./peer.js?lang=en#top")
    ]);
} catch (e) {
    output.textContent = "resolution failed";
}
output.id = "done";
</script>"""
MODULE = b"""export const moduleURL = import.meta.url;
export const detached = import.meta.resolve;"""

# Compare full absolute URLs before removing the ephemeral origin from reports.
EXPECTED = {
    "inline_url": PAGE, "global": "/default.js", "entry_before_redirect": ENTRY,
    "inline_detached": "/app/peer.js", "longest_prefix": "/app/widgets/menu.js",
    "missing_bare": "TypeError", "redirected_url": FINAL, "nested_scope": "/nested.js",
    "parent_scope": "/app/shared.js", "global_prefix": "/icons/star.svg",
    "redirected_detached": "/pkg/nested/peer.js?lang=en#top",
}


@contextmanager
def fixture():
    trace = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def parse_request(self):
            if not super().parse_request():
                return False
            trace.append(self.path if self.command == "GET" and self.path in (PAGE, ENTRY, FINAL)
                         else "unexpected")
            return True

        def do_GET(self):
            if self.path == ENTRY:
                self.send_response(302)
                self.send_header("Location", FINAL)
                body = b""
            elif self.path in (PAGE, FINAL):
                self.send_response(200)
                body = HTML if self.path == PAGE else MODULE
                self.send_header("Content-Type", "text/html" if self.path == PAGE else "text/javascript")
                self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-inline'")
            else:
                return self.send_error(404)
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
    data = json.loads(subprocess.check_output(args, stderr=subprocess.PIPE, timeout=15))
    if data["url"] != origin + PAGE:
        raise ValueError("unexpected navigation")
    return [item["text"] for item in data["elements"]]


def permitted(origin, enabled, request):
    if request.method != "GET":
        return False
    if request.resource_type == "document":
        return request.url == origin + PAGE
    return enabled and request.resource_type == "script" and request.url in (origin + ENTRY, origin + FINAL)


def reference(browser, origin, enabled):
    blocked = []

    def intercept(route):
        if permitted(origin, enabled, route.request):
            route.continue_()
        else:
            blocked.append(True)
            route.abort()

    with browser.new_context(java_script_enabled=enabled, service_workers="block",
                             accept_downloads=False) as context:
        context.route("**/*", intercept)
        page = context.new_page()
        page.set_default_timeout(4000)
        response = page.goto(origin + PAGE, timeout=8000)
        if enabled:
            page.locator("output#done").wait_for(state="attached")
        if not response or response.status != 200 or page.url != origin + PAGE or blocked:
            raise ValueError("unexpected navigation or request")
        return page.locator("output").all_text_contents()


def compare(origin, enabled, texts, trace):
    if trace != ([PAGE, ENTRY, FINAL] if enabled else [PAGE]):
        return ["requests"]
    if not enabled:
        return [] if texts == ["pending"] else ["control"]
    if len(texts) != 1:
        return ["output"]
    try:
        values = json.loads(texts[0])
    except ValueError:
        return ["output"]
    if not isinstance(values, list) or len(values) != len(EXPECTED):
        return ["output"]
    return [key for (key, value), actual in zip(EXPECTED.items(), values, strict=True)
            if actual != (origin + value if value.startswith("/") else value)]


def attempt(adapter, engine, enabled):
    if adapter is None:
        return dict(failed=["launch"], requests=[])
    with fixture() as (origin, trace):
        try:
            texts = (native(adapter.executable, origin, enabled) if engine == "dashdom"
                     else reference(adapter.browser, origin, enabled))
        except Exception:
            return dict(failed=["adapter"], requests=trace)
    failed = compare(origin, enabled, texts, trace)
    return dict(failed=failed, requests=trace)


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
    print(json.dumps(dict(format="dashdom-local-module-resolution-v1", public_corpus_credit=0,
                          fixture_sha256=hashlib.sha256(HTML + b"\0" + MODULE).hexdigest(),
                          dashdom_sha256=sha, expected=EXPECTED, engines=results,
                          verified_by_all=passed if len(results) > 1 else None), indent=2))
    return int(not passed)


if __name__ == "__main__":
    sys.exit(main())
