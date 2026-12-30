"""Check JavaScript crawling, document retries and checkpoint recovery across CLI runs."""
import argparse
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from fixture_http import LoopbackServer

INDEX = """<!doctype html><title>Initial</title>
<link rel="canonical" href="/catalog"><meta name="author" content="Tea Desk">
<main><h1>Starting</h1></main><script src="/script.js"></script>
<script type="application/ld+json">{"@type":"Product","name":"Tea","brand":{"name":"Tea Farm"},
"offers":{"price":49,"priceCurrency":"INR"}}</script>"""
SCRIPT = """document.cookie = 'preview=local-only';
localStorage.setItem('theme', 'local-only');
fetch('/redirect').catch(() => {});
fetch('/no-post', {method:'POST', body:'none'}).catch(() => {});
fetch('/name').then(r => r.text()).then(name => setTimeout(() => {
  document.title = name;
  document.querySelector("main").innerHTML =
    "<h1 id='done'>" + name + "</h1>" +
    "<a href='/next#alpha'>Next</a><a href='/next#beta'>Next again</a>" +
    "<a href='/closed'>Closed</a><a href='/q?secret=omit'>Skip query</a>" +
    "<a rel='nofollow' href='/nofollow'>No</a><a href='https://example.invalid/'>Other</a>" +
    "<form><input name='q' value='private-value'></form>" +
    "<table><tr><th>Tea</th></tr><tr><td>Assam</td></tr></table>";
}, 35));"""
CHILD = """<!doctype html><title>Child</title><main></main><script type="module">
import {label} from "/label.js";
document.querySelector("main").innerHTML = "<h1 id='done'>" +
  (document.cookie || localStorage.getItem('theme') || label) +
  "</h1><a href='/'>Home</a>";
</script>"""
ROUTES = {
    "/robots.txt": ("text/plain", "User-agent: *\nDisallow: /closed\nCrawl-delay: 0.06\n"),
    "/": ("text/html", INDEX),
    "/script.js": ("text/javascript", SCRIPT),
    "/name": ("text/plain", "Southern Tea"),
    "/next": ("text/html", CHILD),
    "/label.js": ("text/javascript", "export const label = 'Fresh';"),
    "/redirect": ("text/plain", ""),
    "/recover": ("text/html", "<title>Recovered</title>"),
}


class Site(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        self.server.calls.append("unexpected POST")
        self.send_error(405)

    def do_GET(self):
        self.server.calls.append("unexpected cookie" if self.headers.get("Cookie") else self.path)
        if self.path not in ROUTES:
            return self.send_error(404)
        if self.path == "/recover" and self.server.calls.count(self.path) == 1:
            self.send_response(503)
            self.send_header("Retry-After", "0")
            self.end_headers()
            return
        mime, body = ROUTES[self.path]
        body = body.encode()
        self.send_response(302 if self.path == "/redirect" else 200)
        if self.path == "/redirect":
            self.send_header("Location", "/closed/item")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "preview=discard")
        self.end_headers()
        self.wfile.write(body)


def check(binary, site, folder):
    seed = f"http://127.0.0.1:{site.server_port}/"
    calls = site.calls

    def invoke(*args, ok=True, url=seed):
        proc = subprocess.run([binary, "--json-errors", "--allow-private-network", "crawl",
                               url, "--delay-ms", "1", *args], capture_output=True, timeout=40)
        if (proc.returncode == 0) != ok:
            raise RuntimeError(f"Unexpected exit {proc.returncode} for {args}: {proc.stderr[-500:]}")
        return json.loads(proc.stdout) if ok else None

    first_dir, second_dir = folder / "first", folder / "second"
    js = ["--javascript", "--wait-for", "#done", "--idle-ms", "30",
          "--overview", "--concurrency", "1", "--max-subrequests", "3"]
    invoke("--idle-ms", "10", ok=False)
    invoke("--max-subrequests", "20", ok=False)
    invoke("--retries", "4", ok=False)
    assert not calls
    static = invoke()
    assert len(static["pages"]) == 1 and static["pages"][0]["title"] == "Initial"
    assert "javascript" not in static and "progress" not in static
    assert calls == ["/robots.txt", "/"]
    calls.clear()
    first = invoke(*js, "--max-pages", "1", "--checkpoint", first_dir)
    assert first["javascript"] == {"subrequests": 3, "over_budget": 0, "blocked_by_robots": 1}, first
    assert first["delay_ms"] == 60 and first["blocked"] == 1 and first["truncated"]
    progress = first["progress"]
    assert progress == {"pending": 1, "skipped_queries": 1, "last_checkpoint": "batch-001.json"}
    assert "private-value" not in json.dumps(first)
    item = first["pages"][0]
    assert item["title"] == "Southern Tea" and item["status"] == 200
    view = item["overview"]
    assert view["author"] == "Tea Desk" and view["canonical"] == seed + "catalog"
    assert view["products"][0]["brand"] == "Tea Farm" and view["products"][0]["price"] == "49"
    assert view["forms"] == 1 and view["table"]["columns"] == ["Tea"]
    assert sorted(calls) == ["/", "/name", "/redirect", "/robots.txt", "/script.js"], calls
    saved = first_dir / progress["last_checkpoint"]
    contents = saved.read_bytes()
    assert not any(k in contents for k in [b"secret", b"local-only", b"Tea", b"closed", b"private-value", b"?"])
    invoke(*js, "--checkpoint", first_dir, ok=False)
    invoke("--resume", saved, ok=False)
    assert len(calls) == 5
    second = invoke(*js, "--resume", saved, "--checkpoint", second_dir)
    assert second["progress"]["pending"] == 0 and second["progress"]["last_checkpoint"] == "batch-002.json"
    assert not second["truncated"] and len(second["pages"]) == 1
    assert second["pages"][0]["text"] == "Fresh Home", second
    assert calls[5:] == ["/robots.txt", "/next", "/label.js"], calls
    assert saved.read_bytes() == contents
    print("Two scripted runs used 8 anonymous GETs. Queue exhausted without repeating the seed.")

    calls.clear()
    retry_url = seed + "recover"
    retry_dir = folder / "retry"
    attempts = ["--max-pages", "1", "--retries", "1"]
    busy = invoke(*attempts, "--checkpoint", retry_dir, url=retry_url)
    assert busy["truncated"] and not busy["pages"] and busy["progress"]["pending"] == 1
    assert busy["retry_failures"][0]["status"] == 503
    pending = retry_dir / busy["progress"]["last_checkpoint"]
    assert calls == ["/robots.txt", "/recover"]
    done = invoke(*attempts, "--resume", pending, "--checkpoint", folder / "done", url=retry_url)
    assert not done["truncated"] and "retry_failures" not in done
    assert done["progress"]["pending"] == 0 and done["progress"]["last_checkpoint"] == "batch-002.json"
    assert len(done["pages"]) == 1 and done["pages"][0]["attempt"] == 2
    assert done["pages"][0]["title"] == "Recovered"
    assert calls == ["/robots.txt", "/recover", "/robots.txt", "/recover"]
    print("A saved HTTP 503 retry succeeded after resume with one document attempt per invocation.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, LoopbackServer(Site) as server:
        server.calls = []
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            check(args.binary.resolve(strict=True), server, Path(tmp))
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
