"""Compare strict and opt-in DashDOM crawl reads with local Playwright engines."""
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import re
import subprocess
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fixture_http import LoopbackServer

ENGINES = ("chromium", "firefox", "webkit", "chrome", "edge", "brave")
PAGE, ROBOTS = "/index.html", "/robots.txt"
HEADER = "<!doctype html><meta charset=utf-8><title>Recovery</title><main>Wait</main>"
CSP = "default-src 'none'; script-src 'self' 'unsafe-inline'"
RESOURCES = {
    ROBOTS: (200, "text/plain", "User-agent: *\nAllow: /\n"),
    "/missing.js": (404, "text/javascript", ""),
    "/throws.js": (200, "text/javascript", """
        document.querySelector("main").textContent = "Chunk";
        throw new TypeError("private callback detail");"""),
}


def case(markup, expected, *, script=None, strict_failure=False, exceptions=0, failed_sources=0):
    return dict(html=HEADER + markup, expected=expected, script=script, strict_failure=strict_failure,
                issues=dict(exceptions=exceptions, failed_sources=failed_sources, blocked_sources=0))


CASES = {
    "healthy": case("""<script>
        document.addEventListener("DOMContentLoaded", () => {
            const main = document.querySelector("main");
            main.textContent = "Ready";
            main.id = "done";
        });
    </script>""", "Ready"),
    "startup_listeners": case("""<script>
        const log = [];
        document.addEventListener("readystatechange", () => {
            log.push("once");
            throw new TypeError("private callback detail");
        }, {once: true, passive: true});
        document.addEventListener("readystatechange", () => log.push(document.readyState));
        document.addEventListener("DOMContentLoaded", {
            handleEvent(event) {
                log.push("ready");
                event.stopImmediatePropagation();
                throw new ReferenceError("private callback detail");
            }
        });
        document.addEventListener("DOMContentLoaded", () => log.push("unexpected"));
        window.onload = () => { log.push("property"); throw new Error("private callback detail"); };
        window.addEventListener("load", () => {
            const main = document.querySelector("main");
            main.textContent = log.join(" ") + " loaded";
            main.id = "done";
        });
    </script>""", "once interactive ready complete property loaded", strict_failure=True, exceptions=3),
    "missing_static_import": case("""<script type=module>
        import "/missing.js";
        document.querySelector("main").textContent = "unexpected";
    </script><script type=module>
        const main = document.querySelector("main");
        main.textContent += " independent";
        main.id = "done";
    </script>""", "Wait independent", script="/missing.js", strict_failure=True, failed_sources=1),
    "late_classic_exception": case("""<script>
        document.addEventListener("DOMContentLoaded", () => {
            const script = document.createElement("script");
            script.src = "/throws.js";
            script.onload = () => { document.querySelector("main").textContent += " script"; };
            document.body.appendChild(script);
        });
        window.addEventListener("load", () => { throw new Error("private callback detail"); });
        window.addEventListener("load", () => queueMicrotask(() => {
            const main = document.querySelector("main");
            main.textContent += " loaded";
            main.id = "done";
        }));
    </script>""", "Chunk script loaded", script="/throws.js", strict_failure=True, exceptions=2),
    "late_classic_missing": case("""<script>
        const script = document.createElement("script");
        script.src = "/missing.js";
        script.onerror = () => { document.querySelector("main").textContent = "Fallback"; };
        document.body.appendChild(script);
        window.addEventListener("load", () => {
            const main = document.querySelector("main");
            main.textContent += " loaded";
            main.id = "done";
        });
    </script>""", "Fallback loaded", script="/missing.js", failed_sources=1),
}


@contextmanager
def fixture(test):
    trace = []
    resources = {PAGE: (200, "text/html", test["html"]), ROBOTS: RESOURCES[ROBOTS]}
    if test["script"]:
        resources[test["script"]] = RESOURCES[test["script"]]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def parse_request(self):
            if not super().parse_request():
                return False
            trace.append(self.path if self.command == "GET" and self.path in resources else "unexpected")
            return True

        def do_GET(self):
            if self.path not in resources:
                return self.send_error(404)
            status, mime, content = resources[self.path]
            body = content.encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with LoopbackServer(Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", trace
        finally:
            server.shutdown()
            thread.join()


def native(binary, origin, test, recover):
    command = [binary, "--allow-private-network", "--allow-origin", origin, "crawl", origin + PAGE,
               "--javascript", "--compare-static", "--extract", "main", "--limit", "1",
               "--max-pages", "1", "--max-depth", "0", "--delay-ms", "0", "--concurrency", "1",
               "--max-subrequests", "1", "--idle-ms", "15", "--wait-for", "main#done"]
    if recover:
        command.append("--recover-scripts")
    raw = subprocess.check_output(command, timeout=15, stderr=subprocess.PIPE)
    if b"private callback detail" in raw:
        return "redaction"
    page, = json.loads(raw)["pages"]
    if page["url"] != origin + PAGE or page["status"] != 200:
        return "navigation"
    if page["control"]["texts"] != ["Wait"]:
        return "control"
    if not recover and "script_issues" in page:
        return "diagnostics"
    if test["strict_failure"] and not recover:
        return "pass" if page.get("error") == "javascript" and "texts" not in page else "strict"
    if page.get("error") or not page["control"]["initialized"]:
        return "read_failed"
    if page.get("texts") != [test["expected"]]:
        return "output"
    if recover and page.get("script_issues") != test["issues"]:
        return "diagnostics"
    return "pass"


def permitted(origin, script, request):
    if request.method != "GET":
        return False
    if request.resource_type == "document":
        return request.url == origin + PAGE
    return bool(script) and request.resource_type == "script" and request.url == origin + script


def reference(browser, origin, test, enabled):
    blocked = []

    def intercept(route):
        if permitted(origin, test["script"] if enabled else None, route.request):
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
            page.locator("main#done").wait_for(state="attached")
        if not response or response.status != 200 or page.url != origin + PAGE or blocked:
            return "navigation"
        texts = page.locator("main").all_text_contents()
    return "pass" if texts == [test["expected"] if enabled else "Wait"] else "output"


def attempt(reader, engine, test, enabled):
    with fixture(test) as (origin, trace):
        try:
            result = reader(engine, origin, test, enabled)
        except Exception:
            return "adapter"
    expected = [ROBOTS, PAGE] if reader is native else [PAGE]
    if test["script"] and (reader is native or enabled):
        expected.append(test["script"])
    return result if trace == expected else "requests"


def evaluate(reader, engine, version):
    modes = ("strict", "recover") if reader is native else ("static", "scripted")
    cases = {name: {mode: attempt(reader, engine, test, enabled)
                    for mode, enabled in zip(modes, (False, True))}
             for name, test in CASES.items()}
    passed = all(value == "pass" for row in cases.values() for value in row.values())
    safe = re.fullmatch(r"(?:dashdom )?\d+(?:\.\d+){1,4}", version)
    return dict(version=version if safe else None, cases=cases, passed=passed)


def launch(pw, name, path):
    browser = getattr(pw, name) if name in ("firefox", "webkit") else pw.chromium
    options = {"chromium_sandbox": True} if browser.name == "chromium" else {}
    if path:
        options["executable_path"] = str(path.resolve(strict=True))
    elif name in ("chrome", "edge"):
        options["channel"] = "chrome" if name == "chrome" else "msedge"
    return browser.launch(**options)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", action="append", choices=ENGINES, default=[])
    for name in ENGINES:
        parser.add_argument("--" + name, type=Path, help=f"Executable override for --browser {name}")
    parser.add_argument("--output", type=Path, help="Save JSON to a new file instead of stdout")
    args = parser.parse_args()
    if "brave" in args.browser and not args.brave:
        parser.error("--browser brave requires --brave PATH")
    binary = args.dashdom.resolve(strict=True)
    with binary.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    version = subprocess.check_output([binary, "--version"], stderr=subprocess.PIPE, timeout=15)
    results = {"dashdom": evaluate(native, binary, version.decode().strip())}
    if args.browser:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for name in dict.fromkeys(args.browser):
                try:
                    browser = launch(pw, name, getattr(args, name))
                except Exception:
                    results[name] = dict(passed=False, error="launch")
                    continue
                with browser:
                    results[name] = evaluate(reference, browser, browser.version)
    passed = all(row["passed"] for row in results.values())
    fixtures = json.dumps([CASES, RESOURCES, CSP], sort_keys=True, separators=(",", ":"))
    report = dict(format="dashdom-local-recovery-v1", public_corpus_credit=0, dashdom_sha256=digest,
                  fixture_sha256=hashlib.sha256(fixtures.encode()).hexdigest(),
                  expected_strict_read_failures=[name for name, test in CASES.items() if test["strict_failure"]],
                  engines=results, verified_by_all=passed if args.browser else None)
    output = json.dumps(report, separators=(",", ":"))
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            print(output, file=stream)
    else:
        print(output)
    return int(not passed)


if __name__ == "__main__":
    sys.exit(main())
