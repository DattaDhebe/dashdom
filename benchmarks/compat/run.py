"""Read-only DashDOM compatibility checks. Defaults to offline fixtures."""

import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import statistics
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect import MANIFEST, Unavailable, collect, sites


def fixtures():
    for name, language, selector, needle, html, javascript in [
        ("heading", "en", "h1", "Departure board", "<h1>Departure   board</h1>", False),
        ("visible-link", "en", "nav a[href]", "North Gate",
         """<nav><a href="/gate"><span>North</span><span hidden>tracker</span><span>Gate</span></a></nav>""",
         False),
        ("title", "ja", "title", "東京の時刻表", "<title>東京の時刻表</title>", False),
        ("table", "ar", "td", "القاهرة", "<table dir=rtl><tr><td>القاهرة</td></tr></table>", False),
        ("link", "fr", "nav a[href]", "Réserver", "<nav><a href='/trip'>Réserver</a></nav>", False),
        ("timer", "es", "#ready", "Próxima salida",
         """<output></output><script>setTimeout(() => {
           const out = document.querySelector("output");
           out.textContent = "Próxima salida"; out.id = "ready";
         }, 25)</script>""", True),
        ("button", "en", "#ready", "Selected",
         """<button>Choose</button><script type=module>
           const button = document.querySelector('button');
           button.addEventListener('click', () => {
             button.textContent = 'Selected'; button.id = 'ready';
           });
           button.click();
         </script>""", True),
    ]:
        yield dict(id=name, group="fixture", language=language, selector=selector,
                   contains=needle, javascript=javascript), html.encode("utf-8")


class Replay(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path, mime, body, javascript = self.server.page
        if path != self.path:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        policy = "default-src 'none'; form-action 'none'"
        if javascript:
            policy += "; script-src 'unsafe-inline'"
        self.send_header("Content-Security-Policy", policy)
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def replay():
    with ThreadingHTTPServer(("127.0.0.1", 0), Replay) as server:
        server.page = ("", "", b"", False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class DashDOM:
    def __init__(self, executable):
        self.executable = executable.resolve(strict=True)
        self.version = subprocess.check_output(
            [self.executable, "--version"], timeout=15, encoding="utf-8").strip()

    def read(self, url, case):
        cmd = [self.executable, "--allow-private-network", "navigate", url,
               "--language", case["language"], "--extract", case["selector"]]
        if case.get("javascript"):
            cmd.extend(["--wait-for", case["selector"], "--timeout-ms", "4000"])
        else:
            cmd.append("--no-js")
        result = subprocess.run(cmd, capture_output=True, timeout=15)
        if result.returncode:
            if b"timed out" in result.stderr:
                raise Unavailable("readiness_timeout")
            raise Unavailable("cli_error")
        data = json.loads(result.stdout)
        if data["url"] != url:
            raise Unavailable("unexpected_navigation")
        return [item["text"] for item in data["elements"]]


class Reference:
    def __init__(self, browser):
        self.browser = browser
        self.version = browser.version

    def read(self, url, case):
        context = self.browser.new_context(
            locale=case["language"], java_script_enabled=bool(case.get("javascript")),
            service_workers="block", accept_downloads=False)
        try:
            # One replay document. Never follow a link or fetch page assets.
            def intercept(route):
                req = route.request
                if req.method == "GET" and req.resource_type == "document" and req.url == url:
                    route.continue_()
                else:
                    route.abort()
            context.route("**/*", intercept)
            page = context.new_page()
            page.set_default_timeout(4000)
            response = page.goto(url, wait_until="domcontentloaded", timeout=15000)
            if response is None or response.status != 200 or page.url != url:
                raise Unavailable("unexpected_navigation")
            matches = page.locator("css=" + case["selector"])
            if case.get("javascript"):
                matches.first.wait_for(state="attached")
            # Mirror DashDOM's markup-based extraction without requiring CSS or layout.
            return matches.evaluate_all("""els => els.slice(0, 100).map(el => {
                const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
                let result = "";
                for (let node; result.length < 4096 && (node = walker.nextNode());) {
                    if (node.parentElement.closest("script,style,template,noscript,[hidden]")) continue;
                    const part = node.data.trim().replace(/\\s+/gu, " ");
                    if (part) result += (result ? " " : "") + part.slice(0, 4096);
                }
                return result.slice(0, 4096);
            })""")
        finally:
            context.close()


def local_endpoint(endpoint):
    url = urlsplit(endpoint)
    if (url.scheme not in ("http", "ws") or url.hostname not in ("127.0.0.1", "::1")
            or not url.port or url.username is not None or url.password is not None
            or url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("Lightpanda requires a dedicated loopback HTTP or WebSocket CDP endpoint")
    return endpoint


def engines(args, stack):
    adapters = {"dashdom": DashDOM(args.dashdom)}
    if not args.browser:
        return adapters
    from playwright.sync_api import sync_playwright
    pw = stack.enter_context(sync_playwright())
    for name in dict.fromkeys(args.browser):
        try:
            if name == "lightpanda":
                browser = pw.chromium.connect_over_cdp(args.lightpanda_cdp, timeout=10000)
            elif name == "firefox":
                browser = pw.firefox.launch()
            else:
                options = {"channel": "msedge" if name == "edge" else "chrome"}
                if name == "chrome" and args.chrome:
                    options = {"executable_path": str(args.chrome.resolve(strict=True))}
                browser = pw.chromium.launch(chromium_sandbox=True, **options)
            if name != "lightpanda":
                stack.callback(browser.close)
            adapters[name] = Reference(browser)
        except Exception:
            adapters[name] = None
    return adapters


def normalize(text):
    return " ".join(text.split()).casefold()


def measure(adapter, url, case):
    if adapter is None:
        return {"result": "launch_failed"}
    start = time.perf_counter()
    try:
        texts = adapter.read(url, case)
        if not texts:
            status = "no_match"
        elif any(normalize(case["contains"]) in normalize(t)[:1000] for t in texts):
            status = "pass"
        else:
            status = "content_mismatch"
    except Unavailable as error:
        status = str(error)
    except subprocess.TimeoutExpired:
        status = "process_timeout"
    except Exception as error:
        # Browser exception text can contain a URL, a response body or a stack.
        status = "timeout" if type(error).__name__ == "TimeoutError" else "adapter_error"
    return {"result": status, "elapsed_ms": round((time.perf_counter() - start) * 1000, 2)}


def summarize(rows, names):
    result = {}
    for name in names:
        checks = [r["engines"][name] for r in rows if "engines" in r]
        durations = [c["elapsed_ms"] for c in checks if c["result"] == "pass"]
        result[name] = {
            "selected": len(rows), "source_unavailable": len(rows) - len(checks),
            "results": dict(Counter(c["result"] for c in checks)),
            "pass_median_ms": statistics.median(durations) if durations else None,
        }
    return result


def run(args):
    candidates = sites()
    cases = [(case, None) for case in candidates[:args.limit]] if args.live else list(fixtures())
    rows = []
    started = datetime.now(timezone.utc).isoformat()
    with ExitStack() as stack:
        adapters = engines(args, stack)
        server = stack.enter_context(replay())
        for index, (case, body) in enumerate(cases):
            row = {"id": case["id"], "group": case["group"]}
            rows.append(row)
            if body is None:
                if index:
                    time.sleep(2)
                start = time.perf_counter()
                try:
                    mime, body = collect(case)
                except Unavailable as error:
                    row["unavailable"] = str(error)
                    continue
                finally:
                    row["collection_ms"] = round((time.perf_counter() - start) * 1000, 2)
            else:
                mime = "text/html; charset=utf-8"
            row["sha256"] = hashlib.sha256(body).hexdigest()
            path = f"/case/{index}"
            server.page = (path, mime, body, bool(case.get("javascript")))
            url = f"http://127.0.0.1:{server.server_port}{path}"
            row["engines"] = {name: measure(adapter, url, case) for name, adapter in adapters.items()}
    return {
        "mode": "public_static_replay" if args.live else "offline_fixtures",
        "started_utc": started, "manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "versions": {k: v.version if v else None for k, v in adapters.items()},
        "summary": summarize(rows, adapters), "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="Fetch public static documents, default 3")
    parser.add_argument("--limit", type=int, help="Number of public candidates, 1 to 100")
    parser.add_argument("--browser", action="append", default=[],
                        choices=("chrome", "edge", "firefox", "lightpanda"))
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--lightpanda-cdp", type=local_endpoint)
    args = parser.parse_args()
    if args.limit is not None and (not args.live or not 1 <= args.limit <= 100):
        parser.error("--limit requires --live and a value from 1 to 100")
    if "lightpanda" in args.browser and not args.lightpanda_cdp:
        parser.error("Supply --lightpanda-cdp for the optional Lightpanda adapter")
    args.limit = args.limit or 3
    report = run(args)
    print(json.dumps(report, indent=2))
    if any(stat["results"].get("pass", 0) != stat["selected"] for stat in report["summary"].values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
