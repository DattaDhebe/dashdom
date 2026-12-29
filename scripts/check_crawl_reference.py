"""Local crawl contract. Browsers supply the DOM, the harness supplies crawl policy."""

import argparse
import hashlib
import json
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urldefrag, urlsplit
from urllib.robotparser import RobotFileParser


PIN = "1.66.1"
MARKER = "local-marker-791"
ROBOTS = "User-agent: *\nDisallow: /news/held\n"
CSS = "main h2"
START = """<base href="/news/">
<link rel="alternate NEXT" href="updates#morning">
<link rel="next" href="held"><link rel="canonical" href="edition">
<link rel="next nofollow" href="skip">
<main id="ready"><h2>Daily news</h2><a href="archive">Archive</a>
<a href="updates#evening">Updates</a><a rel="nofollow" href="skip">Skip</a></main>"""
UPDATES = """<main id="waiting"><h2>Headlines</h2><h2 id="status">Loading</h2></main>
<script>
setTimeout(function () {
  function add(tag, rel, href) {
    const el = document.createElement(tag);
    el.setAttribute('rel', rel);
    el.setAttribute('href', href);
    (tag === 'link' ? document.head : document.body).appendChild(el);
  }
  add('a', '', 'author');
  add('link', 'next', 'details?token=MARKER&page=2');
  add('a', 'alternate next', 'more');
  add('link', 'canonical', 'print');
  add('link', 'canonical', 'print#top');
  document.getElementById('status').textContent = 'Ready';
  document.getElementById('waiting').setAttribute('id', 'ready');
}, 5);
</script>""".replace("MARKER", MARKER)
ARCHIVE = """<link rel="canonical" href="duplicate"><link rel="canonical" href="another">
<main id="ready"><h2>Archive</h2><a href="/start">Return</a></main>"""
PAGES = {"/start": START, "/news/updates": UPDATES, "/news/archive": ARCHIVE}
DETAILS = f"/news/details?token={MARKER}&page=2"
for path, heading in [("/news/edition", "Edition"), (DETAILS, "Full story"),
                      ("/news/more", "More news"), ("/news/author", "Author"), ("/news/print", "Print")]:
    PAGES[path] = f'<main id="ready"><h2>{heading}</h2></main>'

# Fixed oracle. Neither client can earn credit for matching a faulty peer.
ORDER = ["/start", "/news/updates", "/news/archive", "/news/edition",
         DETAILS, "/news/more", "/news/author", "/news/print"]
HEADINGS = [["Daily news"], ["Headlines", "Ready"], ["Archive"], ["Edition"],
            ["Full story"], ["More news"], ["Author"], ["Print"]]
BEFORE = [["Daily news"], ["Headlines", "Loading"], *HEADINGS[2:]]
DEPTHS = [0, 1, 1, 1, 2, 2, 2, 2]


def check(condition, label):
    if not condition:
        raise ValueError(label)


@contextmanager
def fixture():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            requests.append(self.path)
            if self.path == "/robots.txt":
                mime, text = "text/plain", ROBOTS
            elif self.path in PAGES:
                mime, text = "text/html", "<!doctype html><meta charset=utf-8>" + PAGES[self.path]
            else:
                return self.send_error(404)
            data = text.encode()
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


def result(order, depths, texts, before, blocked):
    check(order == ORDER, "document order or exact query")
    check(depths == DEPTHS, "link depth")
    check(texts == HEADINGS, "live extracted texts")
    check(before == BEFORE, "pre-script texts")
    check(blocked == 1, "robots decision")
    return {"paths": [urlsplit(p).path for p in order], "depths": depths, "texts": texts,
            "before": before, "blocked": blocked, "exact_query": True}


def engine(binary):
    with fixture() as (origin, requests):
        command = [str(binary), "--allow-private-network", "--allow-origin", origin, "crawl",
                   origin + "/start", "--javascript", "--pagination", "--canonical", "--extract", CSS,
                   "--compare-static", "--wait-for", "#ready", "--idle-ms", "25", "--max-subrequests", "0",
                   "--max-depth", "2", "--max-pages", "12", "--concurrency", "1", "--delay-ms", "0"]
        proc = subprocess.run(command, capture_output=True, timeout=45)
        check(proc.returncode == 0, "crawl command failed, requires pagination and canonical support")
        check(MARKER.encode() not in proc.stdout + proc.stderr, "query leaked in CLI output")
        data = json.loads(proc.stdout)
        check(data["robots_status"] == 200 and not data["truncated"], "incomplete crawl")
        check(requests[:1] == ["/robots.txt"], "robots request order")
        pages = data["pages"]
        check(all(p["status"] == 200 and not p.get("error") and p["control"]["initialized"]
                  for p in pages), "document status or script initialization")
        displays = [origin + p.replace(MARKER, "%5BREDACTED%5D") for p in ORDER]
        check([p["url"] for p in pages] == displays, "redacted report URLs")
        return result(requests[1:], [p["depth"] for p in pages], [p["texts"] for p in pages],
                      [p["control"]["texts"] for p in pages], data["blocked"])


def destinations(page, origin):
    # A fixture-specific projection of native DOM properties, independent of the CLI.
    links = page.evaluate("""() => Array.from(document.querySelectorAll('link[href], a[href]'),
        e => [e.localName, e.href, Array.from(e.relList, r => r.toLowerCase())])""")
    next_links, anchors, canonicals = [], [], set()
    for tag, url, tokens in links:
        if "nofollow" in tokens or not url.startswith(origin + "/"):
            continue
        path = urldefrag(url).url[len(origin):]
        if "next" in tokens:
            next_links.append(path)
        if tag == "a":
            anchors.append(path)
        elif "canonical" in tokens:
            canonicals.add(path)
    return next_links + anchors + (list(canonicals) if len(canonicals) == 1 else [])


def reference(browser):
    with fixture() as (origin, requests):
        def visit(page, path):
            target = origin + path
            page.route(lambda url: url == target,
                       lambda route: route.continue_() if route.request.method == "GET"
                       and route.request.is_navigation_request() and route.request.frame == page.main_frame
                       else route.abort(), times=1)
            response = page.goto(target, timeout=8000)
            check(response and response.status == 200 and page.url == target, "reference navigation")
            return response

        # Deny by default. Only the current top-level navigation may leave the page.
        with browser.new_context(service_workers="block") as context:
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_default_timeout(8000)
            rules = RobotFileParser()
            rules.parse(visit(page, "/robots.txt").text().splitlines())
            queue, depths, texts, before, denied = ["/start"], [0], [], [], set()
            for i, path in enumerate(queue):
                response = visit(page, path)
                page.locator("#ready").wait_for(state="attached")
                # Parse the actual response without executing scripts a second time.
                static = page.evaluate("""([html, css]) => {
                    const doc = new DOMParser().parseFromString(html, 'text/html');
                    return {texts: Array.from(doc.querySelectorAll(css), e => e.textContent),
                            links: doc.querySelectorAll('a[href], link[href]').length};
                }""", [response.text(), CSS])
                before.append(static["texts"])
                if path == "/news/updates":
                    check(not static["links"], "links present before script")
                texts.append(page.locator(CSS).all_text_contents())
                if depths[i] < 2:
                    for candidate in destinations(page, origin):
                        if not rules.can_fetch("DashDOM", origin + candidate):
                            denied.add(candidate)
                        elif candidate not in queue:
                            queue.append(candidate)
                            depths.append(depths[i] + 1)
            check(denied == {"/news/held"}, "reference robots decision")
            check(requests == ["/robots.txt", *queue], "reference GET trace")
        return result(queue, depths, texts, before, len(denied))


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--browser", action="append", choices=("chrome", "edge", "firefox"), default=[])
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    report = {"schema": 1, "scope": "local crawl fixture", "query_redacted": True,
              "fixture_sha256": digest(Path(__file__)), "engine_sha256": digest(binary),
              "dashdom": engine(binary), "references": {}}
    if args.browser:
        check(version("playwright") == PIN, f"requires Playwright {PIN}")
        from playwright.sync_api import sync_playwright
        report["playwright"] = PIN
        with sync_playwright() as api:
            for name in dict.fromkeys(args.browser):
                options = {"channel": "msedge" if name == "edge" else "chrome"}
                if name == "chrome" and args.chrome:
                    options = {"executable_path": str(args.chrome.resolve(strict=True))}
                with (api.firefox.launch() if name == "firefox" else
                      api.chromium.launch(chromium_sandbox=True, **options)) as browser:
                    observed = reference(browser)
                    check(observed == report["dashdom"], f"{name} comparison")
                    report["references"][name] = {"version": browser.version, "observed": observed}
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    check(MARKER not in text and "127.0.0.1" not in text, "portable report")
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as out:
            out.write(text)
    print(text, end="")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(str(error) if type(error) is ValueError else type(error).__name__) from None
