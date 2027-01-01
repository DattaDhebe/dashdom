"""Verify an Angular lazy route using plain fetch, HttpClient XHR and withFetch.

Run after check_spa_builds.py --build. The pinned compiler and packages are
reused offline. Add --chrome PATH to exercise a local Chrome for Testing.
Use --verify BEFORE.json AFTER.json for an offline comparison of reports.
Reports contain only versions, digests, counts and fixed outcome labels.
"""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
sys.path.insert(0, str(ROOT / "scripts"))
from check_scheduled_callbacks import digest, launch
from check_spa_builds import BUILD
from fixture_http import LoopbackServer
from mcp_client import Worker

SPA = ROOT / "tests/spa"
BACKENDS = ("plain", "xhr", "fetch")
API = "/departures/G24.json"
PAYLOAD = b'{"platform":4,"time":"11:34"}'
ANSWER = "Platform 4 at 11:34"
STEPS = (
    ("mount", None, "/", ["Choose a train", "Take G24"]),
    ("select", "Take G24", "/?train=G24", ["Train G24", "View timetable"]),
    ("lookup", "View timetable", "/timetable?train=G24", ["Departures for G24", ANSWER]),
)
SELECTOR = "train-app h1, train-app button, train-app p"
SOURCES = {"angular/tsconfig.json": "tsconfig.json", "angular/bundle.mjs": "bundle.mjs",
           "angular/index.html": "index.html", "angular-http/main.ts": "main.ts",
           "angular-http/timetable.ts": "timetable.ts"}


def source_bytes(name):
    return (SPA / name).read_bytes().replace(b"\r\n", b"\n")


def documents():
    template = source_bytes("angular/index.html")
    if template.count(b"<body>") != 1:
        raise ValueError("unexpected Angular template")
    return {name: template.replace(b"<body>", f'<body data-backend="{name}">'.encode())
            for name in BACKENDS}


def build():
    lock = source_bytes("package-lock.json")
    manifest = json.loads(lock)
    packages = manifest["packages"]
    installed = BUILD / "node_modules"
    if json.loads((BUILD / "package-lock.json").read_bytes()) != manifest:
        raise ValueError("compiler lock mismatch")
    for package in ("@angular/common", "@angular/core", "@angular/compiler-cli", "@angular/platform-browser",
                    "rxjs", "esbuild", "@babel/core", "typescript"):
        version = json.loads((installed / package / "package.json").read_bytes())["version"]
        if version != packages["node_modules/" + package]["version"]:
            raise ValueError("installed package version mismatch")
    sources = {name: source_bytes(name) for name in SOURCES}
    # A fresh subdirectory keeps ngc and esbuild on the existing dependency
    # tree without reusing any previously emitted chunks.
    with TemporaryDirectory(dir=BUILD, prefix="http-") as temp:
        angular = Path(temp) / "angular"
        angular.mkdir()
        for name, path in SOURCES.items():
            (angular / path).write_bytes(sources[name])
        compiler = installed / "@angular/compiler-cli/bundles/src/bin/ngc.js"
        for command in ([compiler, "-p", "angular/tsconfig.json"], ["angular/bundle.mjs"]):
            subprocess.run(["node", *command], cwd=temp, check=True, capture_output=True, timeout=90)
        scripts = {"/" + p.name: p.read_bytes() for p in sorted((angular / "output").glob("*.js"))}
    pages = documents()
    files = {**scripts, API: PAYLOAD}
    if any(ANSWER.encode() in data for data in [*files.values(), *pages.values()]):
        raise ValueError("answer in static fixture")
    return files, pages


def trace_plan(files):
    def one(prefix):
        matches = [name for name in files if re.fullmatch("/" + prefix + r"-[A-Z0-9]{8}\.js", name)]
        if len(matches) != 1:
            raise ValueError("unexpected chunk list")
        return matches[0]

    plan = ["/", "/app.js", one("chunk"), one("timetable"), API]
    if set(plan[1:]) != set(files):
        raise ValueError("unexpected fixture files")
    return plan


@contextmanager
def fixture(files):
    trace = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path not in files or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                trace.append(None)
                self.send_error(404)
                return
            trace.append(self.path)
            mime = {"/": "text/html", API: "application/json"}.get(self.path, "text/javascript")
            data = files[self.path]
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

    with LoopbackServer(Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", trace
        finally:
            server.shutdown()
            thread.join()


def native(binary, origin, row, visit):
    client = Worker("dashdom", binary, subprocess.DEVNULL)
    try:
        client.deadline = perf_counter_ns() + 60_000_000_000
        client.handshake()

        def step(button, heading):
            if button is None:
                client.call("dashdom_navigate", url=origin + "/")
            else:
                client.call("dashdom_click", target={"role": "button", "name": button})
            client.call("dashdom_wait", selector="train-app h1", text=heading, exact=True, timeout_ms=5000)
            data = client.call("dashdom_extract", selector=SELECTOR, text_only=True)
            return data["url"], data["texts"]

        return visit(step)
    finally:
        row["clean"] = client.close()


def reference(browser, origin, row, visit):
    issues = []

    def intercept(route):
        if route.request.method == "GET" and route.request.url.startswith(origin + "/"):
            route.continue_()
        else:
            issues.append(True)
            route.abort()

    with browser.new_context(service_workers="block", accept_downloads=False) as context:
        context.route("**/*", intercept)
        page = context.new_page()
        page.set_default_timeout(5000)
        page.on("pageerror", lambda _: issues.append(True))

        def step(button, heading):
            if button is None:
                page.goto(origin + "/")
            else:
                page.get_by_role("button", name=button, exact=True).click()
            page.get_by_role("heading", name=heading, exact=True).wait_for()
            return page.url, page.locator(SELECTOR).all_text_contents()

        outcome = visit(step)
    row["clean"] = True
    return "browser_error" if issues else outcome


def attempt(reader, engine, files, document):
    row = {"stage": "startup", "clean": False}
    plan = trace_plan(files)

    def visit(step):
        for stage, button, path, expected in STEPS:
            row["stage"] = stage
            try:
                url, texts = step(button, expected[0])
            except RuntimeError as exc:
                if reader is native and '"code":"timeout"' in str(exc):
                    return "wait_timeout"
                raise
            if trace != (plan if stage == "lookup" else plan[:3]):
                return "requests"
            if url != origin + path:
                return "navigation"
            if texts != expected:
                return "output"
        return "exact"

    with fixture({"/": document, **files}) as (origin, trace):
        try:
            outcome = reader(engine, origin, row, visit)
        except Exception:
            outcome = "adapter"
    if trace != plan:
        outcome = "requests"
    elif not row["clean"] and outcome == "exact":
        outcome = "cleanup"
    return dict(**row, result=outcome, requests=len(trace), passed=outcome == "exact")


def source_pins():
    return {name: sha256(source_bytes(name)).hexdigest() for name in ["package-lock.json", *SOURCES]}


def pins(files, pages):
    trace_plan(files)
    return dict(sources=source_pins(),
                assets={name: sha256(data).hexdigest() for name, data in {**files, **pages}.items()})


def run(binary, chrome):
    files, pages = build()
    versions, hashes, checks = {}, {}, {}

    def evaluate(name, engine, reader):
        checks[name] = {mode: attempt(reader, engine, files, pages[mode]) for mode in BACKENDS}

    hashes["dashdom"] = digest(binary)
    version = subprocess.check_output([binary, "--version"], stderr=subprocess.DEVNULL, timeout=15).decode().strip()
    if not re.fullmatch(r"dashdom \d+\.\d+\.\d+", version):
        raise ValueError("invalid DashDOM version")
    versions["dashdom"] = version
    evaluate("dashdom", binary, native)
    if digest(binary) != hashes["dashdom"]:
        raise ValueError("DashDOM binary changed")
    if chrome:
        from playwright.sync_api import sync_playwright
        hashes["chrome"] = digest(chrome)
        with sync_playwright() as pw, launch(pw, "chrome", chrome) as browser:
            if not re.fullmatch(r"\d+(?:\.\d+){1,3}", browser.version):
                raise ValueError("invalid reference version")
            versions["chrome"] = browser.version
            evaluate("chrome", browser, reference)
        if digest(chrome) != hashes["chrome"]:
            raise ValueError("Chrome binary changed")
    passed = all(row["passed"] for variants in checks.values() for row in variants.values())
    return dict(mode="angular_http_loopback", public_corpus_credit=0, inputs_sha256=pins(files, pages),
                binary_sha256=hashes, versions=versions, checks=checks, passed=passed)


def verify(before, after):
    """Check the two builds, Chrome control and fixed report fields without running executables."""
    def require(condition):
        if not condition:
            raise ValueError("invalid Angular comparison")

    def hashes(entries):
        return all(re.fullmatch("[0-9a-f]{64}", value) for value in entries.values())

    inputs = before["inputs_sha256"]
    require(inputs == after["inputs_sha256"] and set(inputs) == {"sources", "assets"})
    require(inputs["sources"] == source_pins() and hashes(inputs["assets"]))
    files = inputs["assets"].copy()
    for name, data in documents().items():
        require(files.pop(name) == sha256(data).hexdigest())
    require(files[API] == sha256(PAYLOAD).hexdigest())
    plan = trace_plan(files)
    require(before["binary_sha256"]["dashdom"] != after["binary_sha256"]["dashdom"])
    for report in (before, after):
        require(set(report) == {"mode", "public_corpus_credit", "inputs_sha256", "binary_sha256",
                                "versions", "checks", "passed"})
        require(report["mode"] == "angular_http_loopback" and type(report["public_corpus_credit"]) is int
                and report["public_corpus_credit"] == 0)
        engines = set(report["checks"])
        require(engines == {"dashdom", "chrome"} or (report is after and engines == {"dashdom"}))
        require(engines == set(report["versions"]) == set(report["binary_sha256"]))
        require(hashes(report["binary_sha256"]))
        require(re.fullmatch(r"dashdom [0-9]+\.[0-9]+\.[0-9]+", report["versions"]["dashdom"]))
        if "chrome" in engines:
            require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", report["versions"]["chrome"]))
            for field in ("binary_sha256", "versions"):
                require(report[field]["chrome"] == before[field]["chrome"])
        passed = True
        for engine, variants in report["checks"].items():
            require(set(variants) == set(BACKENDS))
            for backend, row in variants.items():
                require(set(row) == {"stage", "clean", "result", "requests", "passed"})
                require(row["stage"] == "lookup" and row["clean"] is True)
                require(type(row["requests"]) is int and row["requests"] == len(plan))
                require(row["result"] in ("exact", "wait_timeout", "output"))
                require(row["passed"] is (row["result"] == "exact"))
                if engine == "chrome" or backend == "plain" or report is after:
                    require(row["passed"])
                passed &= row["passed"]
        require(report["passed"] is passed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--chrome", type=Path, help="Optional local Chrome executable via Playwright")
    parser.add_argument("--output", type=Path, help="Write a new JSON report")
    parser.add_argument("--verify", type=Path, nargs=2, metavar=("BEFORE", "AFTER"),
                        help="Validate paired reports with the same compiled fixtures and a Chrome control")
    args = parser.parse_args()
    if args.verify:
        if args.binary or args.chrome or args.output:
            parser.error("offline verification accepts only two reports")
        try:
            verify(*(json.loads(path.read_bytes()) for path in args.verify))
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            parser.error("invalid Angular comparison or mismatched inputs")
        print("Verified matching fixtures, Chrome control and all three candidate reads.")
        return 0
    if not args.binary:
        parser.error("provide a DashDOM binary or --verify BEFORE AFTER")
    if args.output and args.output.exists():
        parser.error("choose a new report path")
    try:
        report = run(args.binary.resolve(strict=True), args.chrome.resolve(strict=True) if args.chrome else None)
    except Exception as exc:
        parser.error(f"{type(exc).__name__} during setup. Check the local executables and pinned SPA build.")
    data = json.dumps(report, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf8", newline="\n") as stream:
            stream.write(data)
    else:
        sys.stdout.write(data)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
