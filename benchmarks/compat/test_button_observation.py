"""Local CLI checks for one reviewed button observation. No website evidence.

python -B benchmarks/compat/test_button_observation.py --dashdom target/debug/dashdom
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_roster import selector


CLASS_TARGET = "div.quote:nth-child(4) small.author"
CHILD_TARGET = ".panel:first-child > div.quote:nth-child(4) > small.author"


def class_target_markup(text):
    return f"""<section><div class="panel"><i></i><i></i><i></i>
        <div class="quote"><small class="author">{text}</small></div>
        <div class="quote"><small class="author">Other</small></div>
        </div></section>"""


@dataclass(frozen=True)
class Case:
    name: str
    errors: tuple[str, ...] = ()
    effect: str = ""
    extra_html: str = ""
    absent: bool = False
    external: bool = False
    dynamic: bool = False
    restricted: bool = False
    budget: int = 0
    before: tuple[str, ...] = ("--expect-before", "Choose")
    invalid_options: tuple[str, ...] = ()
    target_css: str = ""

    @property
    def invalid(self):
        return bool(self.invalid_options) or not self.before


DOCUMENT = ("document",)
GUARD = ("document", "javascript")
ROUTE = ("request_failed", "document", "javascript")
CASES = (
    Case("exact prior text and one script GET", external=True, budget=1),
    Case("one author in a list", target_css=CLASS_TARGET),
    Case("direct child in the first panel", target_css=CHILD_TARGET),
    Case("asynchronous insertion", absent=True, before=("--expect-absent",)),
    Case("ambiguous disabled duplicate", DOCUMENT,
         extra_html="<button type=button disabled>Show departures</button>"),
    Case("title duplicate", DOCUMENT,
         extra_html="<button type=button title='Show departures'></button>"),
    Case("script blocked before transport", DOCUMENT, restricted=True),
    Case("dynamic script exception", GUARD, dynamic=True, budget=1),
    Case("incorrect prior text", DOCUMENT, before=("--expect-before", "Different")),
    Case("incorrect absence", DOCUMENT, before=("--expect-absent",)),
    Case("unspent script allowance", DOCUMENT, budget=1),
    Case("missing initial condition", before=()),
    Case("retry option", invalid_options=("--retries", "1")),
    Case("recovery option", invalid_options=("--recover-scripts",)),
    Case("fetch", GUARD, "fetch('/forbidden').catch(() => {});"),
    Case("event stream", GUARD, "new EventSource('/forbidden');"),
    Case("web socket", GUARD, "try { new WebSocket('/forbidden'); } catch {}"),
    Case("pre-click web socket", GUARD,
         extra_html="<script>try { new WebSocket('/forbidden').close(); } catch {}</script>"),
    Case("dedicated worker", GUARD, "new Worker('/forbidden');"),
    Case("caught pre-click dedicated worker", GUARD,
         extra_html="<script>try { new Worker('/forbidden').terminate(); } catch {}</script>"),
    Case("pre-click event stream", GUARD,
         extra_html="<script>new EventSource('/forbidden').close();</script>"),
    Case("later fetch", GUARD, "setTimeout(() => fetch('/forbidden').catch(() => {}), 5);"),
    Case("cancelled fetch", GUARD, """
        const controller = new AbortController();
        fetch('/forbidden', {signal: controller.signal}).catch(() => {});
        controller.abort();
    """),
    Case("popup", ROUTE, "window.open('/forbidden');"),
    Case("caught location navigation", ROUTE, "try { location.assign('/forbidden'); } catch {}"),
    Case("caught post", GUARD, "fetch('/forbidden', {method:'POST'}).catch(() => {});"),
    Case("XHR", GUARD, "const req = new XMLHttpRequest(); req.open('GET', '/forbidden'); req.send();"),
    Case("transient history change", ROUTE, """
        history.replaceState(null, '', '/forbidden');
        history.replaceState(null, '', '/read');
    """),
    Case("link navigation", ROUTE, "document.querySelector('a').click();",
         "<a href='/forbidden'>Next</a>"),
    Case("form submission", ROUTE, "document.querySelector('form').requestSubmit();",
         "<form action='/forbidden' method='post'></form>"),
    Case("reentrant click", GUARD, "if (clicks === 1) button.click();"),
    Case("synthetic second click", GUARD,
         "if (clicks === 1) button.dispatchEvent(new Event('click'));"),
)


def fixture(case):
    result = class_target_markup("Static") if case.target_css else "<p id=answer>Static</p>"
    node = "document.querySelector('small.author')" if case.target_css else "document.getElementById('answer')"
    setup = "" if case.absent else node + ".textContent = 'Choose';"
    show = """setTimeout(() => {
        const out = document.createElement('p');
        out.id = 'answer';
        out.textContent = value;
        document.body.appendChild(out);
    }, 5);""" if case.absent else node + ".textContent = value;"
    script = f"""
        const button = document.getElementById('show');
        let clicks = 0;
        {setup}
        button.addEventListener('focus', () => {{ clicks++; }});
        button.addEventListener('click', () => {{
            const value = ++clicks === 1 ? '12:30' : 'Repeated';
            {show}
            {case.effect}
        }});
    """
    if case.dynamic:
        script += """
            const injected = document.createElement('script');
            injected.src = '/app.js';
            document.body.appendChild(injected);
        """
    policy = ""
    if case.restricted:
        policy = """<meta http-equiv="Content-Security-Policy" content="script-src 'unsafe-inline'">
                    <script src="/forbidden"></script>"""
    tag = '<script src="/app.js"></script>' if case.external else f"<script>{script}</script>"
    html = f"""<!doctype html><title>Schedule</title>{policy}
        <button id=show type=button aria-label="Show departures">Times</button>
        {"" if case.absent else result}{case.extra_html}{tag}"""
    return {
        "/robots.txt": ("text/plain", "User-agent: *\nAllow: /\n"),
        "/read": ("text/html", html),
        "/app.js": ("text/javascript", "throw new Error('fixture');" if case.dynamic else script),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def parse_request(self):
        # Record every method, even ones that have no handler.
        if not super().parse_request():
            return False
        self.server.journal.append((self.command, self.path))
        return True

    def do_GET(self):
        if self.path not in self.server.routes:
            self.send_error(404)
            return
        mime, text = self.server.routes[self.path]
        body = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def verify(case, proc, url, journal):
    expected = [("GET", "/robots.txt"), ("GET", "/read")]
    if case.external or case.dynamic:
        expected.append(("GET", "/app.js"))
    check(journal == ([] if case.invalid else expected), f"unexpected HTTP journal {journal!r}")
    if case.invalid:
        check(proc.returncode == 1 and not proc.stdout, "configuration was not rejected")
        check(json.loads(proc.stderr)["diagnostic"]["code"] == "document", "expected CLI error")
        return
    check(proc.returncode == 0, f"CLI exit {proc.returncode} {proc.stderr[:240]!r}")
    report = json.loads(proc.stdout)
    check(report["robots_status"] == 200 and report["delay_ms"] == 2000, "unexpected policy")
    check(not report["truncated"] and not report["blocked"] and not report.get("retry_failures"),
          "blocked, truncated or retried")
    check(report["javascript"] == dict(subrequests=int(case.external or case.dynamic), blocked_by_robots=0,
                                       over_budget=0), "incorrect script accounting")
    page, = report["pages"]
    check((page["url"], page["depth"], page["status"]) == (url, 0, 200), "wrong document")
    check("attempt" not in page and "script_issues" not in page, "unexpected retry or recovery")
    control = dict(texts=[] if case.absent else ["Static"], initialized=not case.restricted,
                   script_candidates=1 + case.extra_html.count("<script>"))
    check(page["control"] == control, "incorrect static control")
    proof = report["observation"]
    if case.errors:
        check(page.get("error") in case.errors, f"unexpected error {page.get('error')!r}")
        check(proof is None, "rejected action produced evidence")
        check(not any(page.get(k) for k in ("text", "texts", "title", "overview")),
              "rejected action retained a final result")
    else:
        check("error" not in page and page["texts"] == ["12:30"], "missing final answer")
        check(proof == dict(initial=[] if case.absent else ["Choose"], clicks=1,
                            network_sealed=True), "incorrect observation")
        check(proof["network_sealed"] is True and type(proof["clicks"]) is int,
              "incorrect evidence types")


def run_case(binary, case):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.routes, server.journal = fixture(case), []
        origin = f"http://127.0.0.1:{server.server_port}"
        url = origin + "/read"
        target = selector({"target_css": case.target_css}) if case.target_css else "#answer"
        args = [binary, "--allow-private-network", "--allow-origin", origin, "--json-errors",
                "crawl", url, "--max-pages", "1", "--max-depth", "0", "--concurrency", "1",
                "--delay-ms", "2000", "--javascript", "--max-subrequests", str(case.budget),
                "--idle-ms", "300", "--compare-static", "--limit", "100", "--extract", target,
                "--observe-button", "Show departures", *case.before, *case.invalid_options]
        thread = Thread(target=server.serve_forever, args=(0.03,), daemon=True)
        thread.start()
        try:
            env = dict(os.environ, NO_PROXY="*", no_proxy="*", TOKIO_WORKER_THREADS="2")
            proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL,
                                  timeout=20, env=env)
        finally:
            server.shutdown()
            thread.join(timeout=2)
        verify(case, proc, url, server.journal)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    binary = parser.parse_args().dashdom.resolve(strict=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = [(c.name, pool.submit(run_case, binary, c)) for c in CASES]
        failed = []
        for name, job in pending:
            try:
                job.result()
            except Exception as exc:
                failed.append(f"{name} – {exc}")
    if failed:
        raise SystemExit("\n".join(failed))
    print(f"{len(CASES)} button observation cases passed on loopback")


if __name__ == "__main__":
    main()
