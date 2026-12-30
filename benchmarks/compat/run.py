"""Read-only DashDOM compatibility checks. Defaults to offline fixtures."""

import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
import csv
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import statistics
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect import MANIFEST, Unavailable, collect, sites
from fixture_http import LoopbackServer

BASELINE = Path(__file__).resolve().parents[2] / "docs/results/compat-windows/static-replay-2.json"
REVIEW = Path(__file__).with_name("expectations-v2.csv")
STRUCTURE = "title, h1, h2, nav a[href], form label, button, table th"


def reviewed_plan(candidates):
    """Freeze historical exclusions and new expectations before contacting a site."""
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    if (baseline["mode"] != "public_static_replay"
            or baseline["manifest_sha256"] != hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
            or [row["id"] for row in baseline["cases"]] != [row["id"] for row in candidates]):
        raise ValueError("Cannot pair a different site manifest with the reference run")
    excluded = {row["id"]: row["unavailable"] for row in baseline["cases"] if "unavailable" in row}
    known = {row["id"] for row in candidates} - excluded.keys()
    updates = {}
    with REVIEW.open(encoding="utf-8", newline="") as file:
        for change in csv.DictReader(file):
            host = change["id"]
            if (host not in known or host in updates or change["selector"] not in
                    {"title", "h1", "h2", "a[href]", "button", "td"}
                    or not change["contains"].strip() or not change["reason"].strip()):
                raise ValueError("Invalid reviewed site expectation")
            updates[host] = {"selector": change["selector"], "contains": change["contains"]}
    return excluded, updates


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
    yield from application_fixtures()


def application_fixtures():
    """Local pages with computed answers. No external assets, credentials or submissions."""
    for name, language, selector, expected, html in [
        ("invoice", "fr", "tfoot td.total", "Total 39 EUR",
         """<table><tbody><tr><td>15</td></tr><tr><td>24</td></tr></tbody><tfoot></tfoot></table>
         <script>
         Promise.resolve().then(() => {
           const cells = document.querySelectorAll("tbody td");
           const sum = Array.from(cells).reduce((n, cell) => n + Number(cell.textContent), 0);
           const foot = document.querySelector("tfoot");
           foot.innerHTML = '<tr><td class="total">Total ' + sum + ' EUR</td></tr>';
         });
         </script>"""),
        ("itinerary", "ja", "output#ready", "東京 / 京都",
         """<form><select name="stop" multiple>
         <option selected>東京</option><option>大阪</option><option selected>京都</option>
         </select></form><output></output><script>
         const params = new URLSearchParams(new FormData(document.querySelector('form')));
         const answer = document.querySelector('output');
         answer.textContent = params.getAll('stop').join(' / ');
         answer.id = 'ready';
         </script>"""),
        ("pagination", "en", "nav a.next[href]", "/trips/list?page=2&stop=A&stop=B",
         """<nav></nav><script>
         const route = new URL('../list?page=1', 'https://example.org/trips/current/');
         route.searchParams.set('page', '2');
         for (const stop of ['A', 'B']) route.searchParams.append('stop', stop);
         const page = document.createElement('a');
         page.href = route.href;
         page.textContent = route.pathname + route.search;
         page.className = 'next';
         document.querySelector('nav').appendChild(page);
         </script>"""),
        ("event-order", "es", "output#ready", "captura > elegido > guardado",
         """<main><button>Elegir</button></main><output></output><script>
         const log = [], root = document.querySelector('main'), item = document.querySelector('button');
         root.addEventListener('click', () => log.push('captura'), true);
         item.addEventListener('click', () => log.push('elegido'), {once:true});
         root.addEventListener('click', () => log.push('guardado'));
         item.click();
         const result = document.querySelector('output');
         result.textContent = log.join(' > ');
         result.id = 'ready';
         </script>"""),
        ("module-fallback", "de", "main[data-source=local]", "Lokaler Fahrplan",
         """<main>Wird geladen</main><script type="module">
         import('unmapped-time-table').catch(() => {
           const root = document.querySelector('main');
           root.textContent = 'Lokaler Fahrplan';
           root.dataset.source = 'local';
         });
         </script>"""),
        ("replacement", "ar", "#catalog article[data-code=abc] h2", "دفتر أزرق",
         """<section id="catalog" dir="rtl"><article>انتظار</article></section><script>
         setTimeout(() => {
           const root = document.getElementById('catalog');
           root.querySelector('article').remove();
           root.insertAdjacentHTML('beforeend', '<article data-code="abc"><h2>دفتر <span>أزرق</span></h2></article>');
         }, 10);
         </script>"""),
        ("storage-write", "en", "output#saved", "compact English",
         """<output></output><script>
         localStorage.setItem('display', 'compact');
         sessionStorage.setItem('locale', 'English');
         const result = document.querySelector('output');
         result.textContent = localStorage.getItem('display') + ' ' + sessionStorage.getItem('locale');
         result.id = 'saved';
         </script>"""),
        ("fresh-context", "pt", "output#default", "amplo Português",
         """<output></output><script>
         const result = document.querySelector('output');
         result.textContent = (localStorage.getItem('display') || 'amplo') + ' ' +
                              (sessionStorage.getItem('locale') || 'Português');
         result.id = 'default';
         </script>"""),
    ]:
        yield dict(id=name, group="local_application", language=language, selector=selector,
                   contains=expected, javascript=True), html.encode("utf-8")
    yield from workflow_fixtures()


def workflow_fixtures():
    """Observe one exact final result after several local JavaScript actions."""
    for name, language, expected, html in [
        ("superseded-search", "fr", "AbortError | Montréal",
         """<output></output><script>
         const cities = ['Montpellier', 'Montréal', 'Moncton'];
         function search(prefix, signal, delay) {
           return new Promise((resolve, reject) => {
             const id = setTimeout(() => resolve(cities.filter(c => c.startsWith(prefix))), delay);
             signal.addEventListener('abort', () => {
               clearTimeout(id);
               reject(signal.reason);
             }, {once:true});
           });
         }
         const previous = new AbortController();
         const stale = search('Mon', previous.signal, 50).catch(error => error.name);
         previous.abort();
         const current = search('Montr', new AbortController().signal, 5);
         Promise.all([stale, current]).then(([cancelled, matches]) => {
           const result = document.querySelector('output');
           result.textContent = cancelled + ' | ' + matches.join(', ');
           result.id = 'ready';
         });
         </script>"""),
        ("history-roundtrip", "de", "Archiv / Fahrplan",
         """<output></output><script>
         // Same URL keeps replay on the original document in every engine.
         history.replaceState({view:'Archiv'}, '', location.href);
         const route = {view:'Fahrplan'};
         history.pushState(route, '', location.href);
         route.view = 'Geändert';
         const views = [];
         addEventListener('popstate', event => {
           views.push(event.state.view);
           if (views.length === 1) {
             setTimeout(() => history.forward(), 0);
           } else {
             const result = document.querySelector('output');
             result.textContent = views.join(' / ');
             result.id = 'ready';
           }
         });
         setTimeout(() => history.back(), 5);
         </script>"""),
        ("changing-filters", "mr", "पुणे + दिल्ली | pune,delhi",
         """<form><select name="city" multiple></select></form><output></output><script>
         const form = document.querySelector('form'), picker = document.querySelector('select');
         for (const [label, code] of [['पुणे', 'pune'], ['मुंबई', 'mumbai'], ['दिल्ली', 'delhi']]) {
           picker.add(new Option(label, code));
         }
         picker.options[1].selected = true;
         form.addEventListener('change', event => {
           const labels = Array.from(event.target.selectedOptions, option => option.textContent);
           const result = document.querySelector('output');
           result.textContent = labels.join(' + ') + ' | ' + new FormData(form).getAll('city').join(',');
           result.id = 'ready';
         });
         for (const option of picker.options) option.selected = option.value !== 'mumbai';
         picker.dispatchEvent(new Event('change', {bubbles:true}));
         </script>"""),
        ("delegated-tabs", "es", "Ofertas | 2 billetes",
         """<nav><button aria-controls="all" aria-selected="true">Todo</button>
         <button aria-controls="deals" aria-selected="false"><span>Ofertas</span></button></nav>
         <section id="all">5 billetes</section><section id="deals" hidden>2 billetes</section>
         <output></output><script>
         document.querySelector('nav').addEventListener('click', event => {
           const tab = event.target.closest('button');
           for (const item of document.querySelectorAll('nav button')) {
             item.setAttribute('aria-selected', String(item === tab));
             document.getElementById(item.getAttribute('aria-controls')).hidden = item !== tab;
           }
           const result = document.querySelector('output');
           result.textContent = document.querySelector('button[aria-selected=true]').textContent +
             ' | ' + Array.from(document.querySelectorAll('section:not([hidden])'), el => el.textContent).join(', ');
           result.id = 'ready';
         });
         document.querySelector('button span').click();
         </script>"""),
        ("load-more", "ja", "東京 → 京都 → 大阪",
         """<ul><li data-id="1">東京</li><li data-id="2">京都</li></ul>
         <button>もっと見る</button><output></output><script>
         const button = document.querySelector('button'), list = document.querySelector('ul');
         button.addEventListener('click', () => {
           button.disabled = true;
           setTimeout(() => {
             const seen = new Set(Array.from(list.querySelectorAll('li'), el => el.dataset.id));
             for (const [id, name] of [['2', '京都'], ['3', '大阪']]) {
               if (seen.has(id)) continue;
               const row = document.createElement('li');
               row.dataset.id = id;
               row.textContent = name;
               list.appendChild(row);
             }
             button.remove();
             const result = document.querySelector('output');
             result.textContent = Array.from(list.querySelectorAll('li[data-id]'), el => el.textContent).join(' → ');
             result.id = 'ready';
           }, 10);
         });
         button.click();
         </script>"""),
    ]:
        yield dict(id=name, group="local_application", language=language, selector="output#ready",
                   contains=expected, javascript=True, exact=True), html.encode("utf-8")


class Replay(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def parse_request(self):
        if not super().parse_request():
            return False
        with self.server.count_lock:
            self.server.requests += 1
        return True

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
    with LoopbackServer(Replay) as server:
        server.page = ("", "", b"", False)
        server.requests, server.count_lock = 0, threading.Lock()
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

    @contextmanager
    def session(self, url, case):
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
            yield page
        finally:
            context.close()

    def read(self, url, case):
        with self.session(url, case) as page:
            matches = page.locator("css=" + case["selector"])
            if case.get("javascript"):
                matches.first.wait_for(state="attached")
            return self.texts(matches)

    @staticmethod
    def texts(matches):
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


def measure(adapter, url, case, *, structure=False):
    if adapter is None:
        return {"result": "launch_failed"}
    start = time.perf_counter()
    try:
        texts = adapter.read(url, {**case, "selector": STRUCTURE} if structure else case)
        if structure:
            # Keep order, duplicates, empty matches and case. Never emit page text.
            items = [" ".join(t.split())[:1000] for t in texts[:100]]
            encoded = json.dumps(items, ensure_ascii=True, separators=(",", ":")).encode()
            return {"result": "read", "matches": len(items),
                    "nonempty": sum(bool(t) for t in items),
                    "text_sha256": hashlib.sha256(encoded).hexdigest()}
        if not texts:
            status = "no_match"
        elif case.get("exact"):
            status = ("pass" if [" ".join(t.split()) for t in texts] == [case["contains"]]
                      else "content_mismatch")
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


def summarize(rows, names, key="engines"):
    result = {}
    for name in names:
        checks = [r.get(key, r["engines"])[name] for r in rows if "engines" in r]
        durations = [c["elapsed_ms"] for c in checks if c["result"] == "pass"]
        result[name] = {
            "selected": len(rows), "source_unavailable": len(rows) - len(checks),
            "results": dict(Counter(c["result"] for c in checks)),
            "pass_median_ms": statistics.median(durations) if durations else None,
        }
    return result


def recovery_ids(first):
    """Allow one separate follow-up only before a document could have been requested."""
    if first.get("collection") != "fresh-v1":
        raise ValueError("Recovery requires a complete first attempt")
    # collect() waits at least two seconds after robots before any page GET.
    return [r["id"] for r in first["cases"]
            if r.get("unavailable") == "transport_or_encoding_error"
            and r.get("phase") in (None, "resolve", "robots") and r["collection_ms"] < 1000]


def run(args, *, recovery=None):
    candidates = sites()
    fresh = getattr(args, "fresh", False) or recovery is not None
    reviewed = getattr(args, "reviewed", False) or fresh
    excluded, updates = reviewed_plan(candidates) if reviewed else ({}, {})
    if fresh:
        excluded = {}
    cases = [(case, None) for case in candidates[:args.limit]] if args.live else list(fixtures())
    if recovery is not None:
        selected = recovery_ids(recovery)
        cases = [(case, body) for case, body in cases if case["id"] in selected]
        if not cases or len(cases) != len(selected):
            raise ValueError("No complete recovery cohort")
    rows = []
    started = datetime.now(timezone.utc).isoformat()
    manifest_hash = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
    if reviewed:
        review_hash = hashlib.sha256(REVIEW.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    last_read = None
    interrupted = 0
    with ExitStack() as stack:
        adapters = engines(args, stack)
        if fresh:
            binary = hashlib.sha256(args.dashdom.read_bytes()).hexdigest()
            if recovery is not None and (binary != recovery["dashdom_sha256"]
                                         or adapters.keys() != recovery["versions"].keys()):
                raise ValueError("Recovery requires the same DashDOM binary and browser selection")
        server = stack.enter_context(replay())
        for index, (case, body) in enumerate(cases):
            if recovery is not None and interrupted >= 3:
                break
            row = {"id": case["id"], "group": case["group"]}
            rows.append(row)
            if body is None:
                if case["id"] in excluded:
                    row.update(unavailable=excluded[case["id"]], carried_forward=True)
                    continue
                if last_read is not None:
                    # Local replay counts toward the minimum two seconds between public reads.
                    time.sleep(max(0, 2 - (time.perf_counter() - last_read)))
                start = time.perf_counter()
                try:
                    mime, body = collect(case)
                    interrupted = 0
                except Unavailable as error:
                    row["unavailable"] = str(error)
                    interrupted = interrupted + 1 if str(error) == "transport_or_encoding_error" else 0
                    if error.phase is not None:
                        row.update(phase=error.phase, category=error.category)
                    continue
                finally:
                    last_read = time.perf_counter()
                    row["collection_ms"] = round((last_read - start) * 1000, 2)
            else:
                mime = "text/html; charset=utf-8"
            row["sha256"] = hashlib.sha256(body).hexdigest()
            path = f"/case/{index}"
            server.page = (path, mime, body, bool(case.get("javascript")))
            url = f"http://127.0.0.1:{server.server_port}{path}"
            row["engines"] = {name: measure(adapter, url, case) for name, adapter in adapters.items()}
            if case["id"] in updates:
                revised = {**case, **updates[case["id"]]}
                row["reviewed_engines"] = {
                    name: measure(adapter, url, revised) for name, adapter in adapters.items()
                }
            if fresh:
                row["structure"] = {
                    name: measure(adapter, url, case, structure=True) for name, adapter in adapters.items()
                }
    report = {
        "mode": "public_static_replay" if args.live else "offline_fixtures",
        "started_utc": started, "manifest_sha256": manifest_hash,
        "versions": {k: v.version if v else None for k, v in adapters.items()},
        "summary": summarize(rows, adapters), "cases": rows,
    }
    if reviewed:
        report.update(review_sha256=review_hash,
                      carried_forward=sum(bool(row.get("carried_forward")) for row in rows),
                      reviewed_summary=summarize(rows, adapters, "reviewed_engines"))
    if fresh:
        report.update(collection="fresh-v1", structure_selector=STRUCTURE, dashdom_sha256=binary,
                      finished_utc=datetime.now(timezone.utc).isoformat())
    if recovery is not None:
        report.update(collection="recovery-v1", eligible=len(selected), unattempted=selected[len(rows):],
                      first_sha256=hashlib.sha256(json.dumps(recovery, sort_keys=True).encode()).hexdigest())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--live", action="store_true", help="Fetch public static documents, default 3")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reviewed", action="store_true",
                      help="Pair frozen and reviewed expectations on the previously available cohort")
    mode.add_argument("--fresh", action="store_true",
                      help="Collect each selected site once, score both manifests and compare ordered text")
    mode.add_argument("--recover", type=Path, help="Separate follow-up for early transport failures only")
    parser.add_argument("--limit", type=int, help="Number of public candidates, 1 to 100")
    parser.add_argument("--browser", action="append", default=[],
                        choices=("chrome", "edge", "firefox", "lightpanda"))
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--lightpanda-cdp", type=local_endpoint)
    args = parser.parse_args()
    if (args.reviewed or args.fresh) and not args.live:
        parser.error("--reviewed and --fresh require --live")
    if args.limit is not None and (not args.live or not 1 <= args.limit <= 100):
        parser.error("--limit requires --live and a value from 1 to 100")
    if "lightpanda" in args.browser and not args.lightpanda_cdp:
        parser.error("Supply --lightpanda-cdp for the optional Lightpanda adapter")
    first = None
    if args.recover:
        if not args.live or args.limit != 100:
            parser.error("--recover requires --live --limit 100")
        from score import score
        first = json.loads(args.recover.read_bytes())
        score(first)
    args.limit = args.limit or 3
    report = run(args, recovery=first)
    print(json.dumps(report, indent=2))
    if report.get("unattempted") or any(stat["results"].get("pass", 0) != stat["selected"]
           for summary in [report["summary"], report.get("reviewed_summary", {})]
           for stat in summary.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
