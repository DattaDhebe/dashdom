"""Interrupt real CLI crawls at a committed prefix and compare each export after resume."""
import argparse
from collections import Counter
import csv
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import subprocess
import tempfile
from threading import Barrier, BrokenBarrierError, Event, Thread
import time


DOCUMENTS = ("/seed", "/first", "/pending")
GETS = Counter(("/robots.txt", "/map.xml", *DOCUMENTS))
FORMATS = {"jsonl": "jsonl", "csv": "csv", "markdown": "md"}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Run:
    def __init__(self, phase):
        self.phase = phase
        self.calls = []
        self.peers = Barrier(2, timeout=10)
        self.pending = Event()
        self.release = Event()


class Site(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        run = self.server.run
        run.calls.append(self.path)
        if self.path not in self.server.routes:
            return self.send_error(404)
        # Neither depth-one response can finish until both requests are in flight.
        if self.path in ("/first", "/pending") and run.phase != "resume":
            try:
                run.peers.wait()
            except BrokenBarrierError:
                return self.send_error(503)
            if self.path == "/pending" and run.phase == "interrupt":
                run.pending.set()
                run.release.wait(timeout=20)
                run.pending.clear()
                return
        mime, body = self.server.routes[self.path]
        encoded = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def routes(origin):
    return {
        "/robots.txt": ("text/plain", "User-agent: *\nDisallow: /blocked\n"
                        f"Sitemap: {origin}/blocked.xml\nSitemap: {origin}/map.xml\n"),
        "/map.xml": ("application/xml", '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                     f"<url><loc>{origin}/first</loc></url>"
                     f"<url><loc>{origin}/blocked</loc></url>"
                     f"<url><loc>{origin}/pending</loc></url></urlset>"),
        "/seed": ("text/html", '<title>Seed</title><h1>Start</h1><a href="/first">First</a>'),
        "/first": ("text/html", '<title>=1+2</title><h1>京都, "east"</h1>'),
        "/pending": ("text/html", "<title>Last</title><h1>&lt;plain&gt;</h1>"),
    }


def interrupt(command, run, checkpoint):
    # Poll the checkpoint, never an estimated time to fetch the two documents.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    _, stderr = child.communicate(timeout=5)
                    raise RuntimeError(f"CLI exited before interruption {stderr[-500:]!r}")
                if run.pending.is_set():
                    try:
                        saved = json.loads(checkpoint.read_bytes())
                    except (FileNotFoundError, PermissionError, json.JSONDecodeError):
                        pass  # The checkpoint can still be in the middle of a write.
                    else:
                        require(saved["export"]["records"] == 2, saved)
                        child.kill()
                        child.communicate(timeout=10)
                        require(child.returncode != 0, "Crawl finished before interruption")
                        return saved
                time.sleep(0.02)
            raise TimeoutError(f"No two-page checkpoint after GETs {run.calls}")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
            run.release.set()


def verify_export(kind, data, pages):
    text = data.decode("utf-8")
    if kind == "jsonl":
        require([json.loads(line) for line in text.splitlines()] == pages, "JSONL page mismatch")
    elif kind == "csv":
        rows = list(csv.DictReader(io.StringIO(text, newline=""), strict=True))
        require([r["url"] for r in rows] == [p["url"] for p in pages], rows)
        require(rows[1]["title"] == "'=1+2", "Missing CSV formula guard")
        require(rows[1]["text"] == '京都, "east"', "CSV quoted field changed")
        require([json.loads(r["texts"]) for r in rows] == [p["texts"] for p in pages], rows)
    else:
        urls = [line.removeprefix("**URL** ") for line in text.splitlines()
                if line.startswith("**URL** ")]
        require(urls == [p["url"] for p in pages], urls)
        require(text.count("# Crawl report\n") == 1, "Repeated Markdown header")
        require("&lt;plain&gt;" in text and "<plain>" not in text, "Unescaped page content")


def check(binary, site, folder, kind):
    urls = [site.origin + path for path in DOCUMENTS]
    filename = "pages." + FORMATS[kind]
    checkpoint = folder / "interrupt" / "batch-002.json"
    counts = {}

    def invoke(phase):
        run = site.run = Run(phase)
        command = [binary, "--allow-private-network", "--allow-origin", site.origin,
                   "crawl", urls[0], "--concurrency", "2", "--delay-ms", "0",
                   "--max-pages", "3", "--max-depth", "1", "--extract", "h1",
                   "--format", kind, "--output", folder / phase]
        # The first checkpoint already includes the destinations discovered in the map.
        command += ["--resume", checkpoint] if phase == "resume" else ["--sitemaps"]
        if phase == "interrupt":
            result = interrupt(command, run, checkpoint)
        else:
            child = subprocess.run(command, capture_output=True, timeout=60)
            require(child.returncode == 0, f"{kind} {phase} failed {child.stderr[-500:]!r}")
            result = json.loads(child.stdout)
            require(result["progress"]["pending"] == 0, result)
        counts[phase] = Counter(run.calls)
        return result

    folder.mkdir()
    clean = invoke("clean")
    pages = clean["pages"]
    require([p["url"] for p in pages] == urls and all(p["status"] == 200 for p in pages), pages)
    require([p["depth"] for p in pages] == [0, 1, 1], pages)
    require(clean["sitemaps"]["pages_queued"] == 1, clean)
    require(clean["blocked"] == 1, "Expected the document /blocked to be denied")
    require(clean["sitemaps"]["blocked_by_robots"] == 1, "Expected /blocked.xml to be denied")
    data = (folder / "clean" / filename).read_bytes()
    verify_export(kind, data, pages)

    saved = invoke("interrupt")
    require(saved["pending"] == [[urls[2], 1]], saved)
    saved_bytes = checkpoint.read_bytes()
    partial = folder / "interrupt" / filename
    prefix = partial.read_bytes()
    require(len(prefix) == saved["export"]["bytes"] < len(data) and data.startswith(prefix),
            "Interrupted output was not the committed prefix")
    resumed = invoke("resume")
    require(resumed["pages"] == pages[2:], resumed)
    require((folder / "resume" / filename).read_bytes() == data, f"{kind} changed after resume")
    require(partial.read_bytes() == prefix and checkpoint.read_bytes() == saved_bytes,
            "Resume modified the source export or checkpoint")
    require(counts["interrupt"] == counts["clean"] == GETS, counts)
    require(counts["resume"] == Counter(("/robots.txt", "/pending")), counts)
    return {"format": kind, "bytes": len(data), "pages": len(pages), "gets": counts,
            "committed_before_interrupt": saved["export"]["records"], "identical_bytes": True,
            "replayed_uncommitted_gets": counts["resume"] - Counter(["/robots.txt"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    binary = parser.parse_args().binary.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Site) as site:
        site.origin = f"http://127.0.0.1:{site.server_port}"
        site.routes = routes(site.origin)
        thread = Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            results = [check(binary, site, Path(tmp) / kind, kind) for kind in FORMATS]
        finally:
            site.shutdown()
            thread.join(timeout=5)
    print(json.dumps({"passed": True, "exports": results}, sort_keys=True))


if __name__ == "__main__":
    main()
