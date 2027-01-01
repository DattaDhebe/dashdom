"""Compare UTF-8, binary response and in-memory Blob reads over loopback.

python -B scripts/check_blob_reads.py BINARY [--chrome PATH] [--all-browsers] [--output NEW.json]
python -B scripts/check_blob_reads.py --verify BEFORE.json AFTER.json
"""

import argparse
import asyncio
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import sys
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_scheduled_callbacks import digest, launch
from compat.mcp_reads import call
from compat.soak import Worker
from fixture_http import LoopbackServer


EXTRA = ("edge", "firefox", "webkit")
BUTTON, SELECTOR = "Preview ticket", "button, output"
TITLE = "京都 Express"
# Binary timetable record: marker, flags, departure hour and minute, platform,
# UTF-8 destination and an 8-bit checksum over all preceding bytes.
RECORD = bytes([255, 0, 16, 25, 7]) + TITLE.encode()
DATA = {
    "text": ("/board.txt", "text/plain; charset=utf-8", f"{TITLE}|16:25|7".encode()),
    "binary": ("/board.bin", "application/octet-stream", RECORD + bytes([sum(RECORD) % 256])),
}
SCRIPTS = {
    "text": """
    const response = await fetch("/board.txt");
    const [title, time, platform] = (await response.text()).split("|");
    return [title, time, platform].join(" / ");
""",
    "binary": """
    const response = await fetch("/board.bin"), copy = response.clone();
    const buffer = await response.arrayBuffer(), record = new Uint8Array(buffer);
    if (!(buffer instanceof ArrayBuffer) || !response.bodyUsed || copy.bodyUsed) throw Error();
    const raw = await copy.bytes();
    if (!(raw instanceof Uint8Array) || !copy.bodyUsed || raw.length !== record.length ||
        !raw.every((byte, i) => byte === record[i])) throw Error();
    const sum = record.slice(0, -1).reduce((total, byte) => total + byte, 0);
    if (record[0] !== 255 || record[1] !== 0 || (sum & 255) !== record.at(-1)) throw Error();
    const title = new TextDecoder("utf-8", {fatal: true}).decode(record.subarray(5, -1));
    return [title, record[2] + ":" + record[3], record[4]].join(" / ");
""",
    "preview": """
    const fields = new Uint8Array([0, 71, 50, 52, 0]);
    const ticket = new Blob([fields.subarray(1, 4), new Blob([" → 東京"])], {type:"TEXT/PLAIN"});
    fields.fill(0);
    const url = URL.createObjectURL(ticket);
    let file;
    try {
        const response = await fetch(url);
        file = await response.blob();
        if (response.status !== 200 || !response.bodyUsed || !(file instanceof Blob) ||
            response.headers.get("content-type") !== "text/plain" || file.type !== ticket.type ||
            response.headers.get("content-length") !== String(file.size)) throw Error();
    } finally { URL.revokeObjectURL(url); }
    try { await fetch(url); return "Still available"; }
    catch (error) { if (!(error instanceof TypeError)) throw error; }
    return [await file.slice(0, 3).text(), await file.slice(8).text(), file.size].join(" / ");
""",
}


def page(name):
    button = f"<button>{BUTTON}</button>" if name == "preview" else ""
    begin = ('document.querySelector("button").onclick = read; output.textContent = "Ready";'
             if button else "read();")
    return ("""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
""" + button + """<output>Wait</output><script>
const output = document.querySelector("output");
async function load() {
""" + SCRIPTS[name] + """
}
async function read() {
    try { output.textContent = await load(); }
    catch { output.textContent = "Unavailable"; }
    output.id = "done";
}
""" + begin + "</script>").encode()


PAGES = {name: page(name) for name in SCRIPTS}
EXPECTED = {
    "text": {"static": ["Wait"], "scripted": ["京都 Express / 16:25 / 7"]},
    "binary": {"static": ["Wait"], "scripted": ["京都 Express / 16:25 / 7"]},
    "preview": {"static": [BUTTON, "Wait"], "scripted": [BUTTON, "Ready"],
                "click": [BUTTON, "G24 / 東京 / 14"]},
}


@contextmanager
def fixture(name, *, document=None):
    files = {"/": ("text/html; charset=utf-8", PAGES[name] if document is None else document)}
    if name in DATA:
        path, mime, body = DATA[name]
        files[path] = (mime, body)
    trace = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def parse_request(self):
            if not super().parse_request():
                return False
            if (self.command != "GET" or self.path not in files or
                    self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"):
                trace.append(None)
                self.send_error(404)
                return False
            trace.append(self.path)
            return True

        def do_GET(self):
            mime, body = files[self.path]
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with LoopbackServer(Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.04,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", trace
        finally:
            server.shutdown()
            thread.join()


async def native(binary, origin, steps, row):
    url = origin + "/"
    proc = await asyncio.create_subprocess_exec(
        binary, "--allow-private-network", "--allow-origin", origin, "mcp",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    worker = Worker(proc, [])
    try:
        row["version"] = await asyncio.wait_for(worker.handshake(), 30)
        for phase, expected in steps.items():
            row["phase"] = phase
            if phase == "click":
                result = await call(worker, "dashdom_click", target={"role": "button", "name": BUTTON})
            else:
                result = await call(worker, "dashdom_navigate", url=url, javascript=phase == "scripted")
            if not result or result["url"] != url:
                return False
            if phase == next(reversed(steps)):
                if not await call(worker, "dashdom_wait", selector="output#done", timeout_ms=5000):
                    return False
            output = await call(worker, "dashdom_extract", selector=SELECTOR, text_only=True)
            if not output or output["texts"] != expected:
                return False
        return True
    finally:
        if not await worker.close():
            raise RuntimeError("MCP shutdown failed")


def reference(browser, origin, steps, row):
    url = origin + "/"
    row["version"] = browser.version
    errors = []

    def intercept(route):
        if route.request.method == "GET" and route.request.url.startswith((url, "blob:" + url)):
            route.continue_()
        else:
            errors.append("network")
            route.abort()

    for phase in ("static", "scripted"):
        row["phase"] = phase
        with browser.new_context(java_script_enabled=phase == "scripted", service_workers="block",
                                 accept_downloads=False) as context:
            context.route("**/*", intercept)
            tab = context.new_page()
            tab.on("pageerror", lambda _: errors.append("javascript"))
            tab.set_default_timeout(5000)
            response = tab.goto(url)
            if not response or response.status != 200:
                return False
            if phase == "scripted":
                if "click" in steps:
                    if tab.url != url or tab.locator(SELECTOR).all_text_contents() != steps[phase]:
                        return False
                    row["phase"] = phase = "click"
                    tab.get_by_role("button", name=BUTTON, exact=True).click()
                tab.locator("output#done").wait_for(state="attached")
            if tab.url != url or tab.locator(SELECTOR).all_text_contents() != steps[phase]:
                return False
    return not errors


def evaluate(reader):
    checks = {}
    for name, steps in EXPECTED.items():
        row = checks[name] = dict(phase="startup", passed=False)
        with fixture(name) as (origin, trace):
            try:
                passed = reader(origin, steps, row)
            except Exception:
                passed = False
                row["error"] = "adapter"
        plan = ["/", "/"] + ([DATA[name][0]] if name in DATA else [])
        if trace != plan:
            row["phase"] = "requests"
        elif passed:
            row.update(phase="complete", passed=True)
        row["requests"] = len(trace)
    return checks


def pins():
    return dict(page_sha256={name: sha256(page).hexdigest() for name, page in PAGES.items()},
                feed_sha256={path: sha256(mime.encode() + b"\0" + body).hexdigest()
                             for path, mime, body in DATA.values()},
                expected_sha256=sha256(json.dumps(EXPECTED, sort_keys=True).encode()).hexdigest())


def report(hashes, checks):
    return dict(mode="blob_reads_loopback", public_corpus_credit=0, **pins(),
                binary_sha256=hashes, checks=checks,
                passed=all(row["passed"] for rows in checks.values() for row in rows.values()))


def verify(before, after, all_browsers=False):
    """Check a passing text control and two repaired tasks against Chrome."""
    def require(condition):
        if not condition:
            raise ValueError("invalid binary read comparison")

    require(before["binary_sha256"]["dashdom"] != after["binary_sha256"]["dashdom"])
    for trial, fixed in ((before, False), (after, True)):
        hashes = trial["binary_sha256"]
        require(set(hashes) == {"dashdom", "chrome"} or (fixed and set(hashes) == {"dashdom"}))
        # Chrome and DashDOM use pinned executables. Playwright supplies
        # the extra browsers by channel or installation and reports versions.
        extra = set(trial["checks"]) - set(hashes)
        if extra or (all_browsers and fixed):
            require(fixed and extra == set(EXTRA) and "chrome" in hashes)
        checks = {}
        for engine in (*hashes, *extra):
            if engine in hashes:
                require(re.fullmatch(r"[0-9a-f]{64}", hashes[engine]))
            version = trial["checks"][engine]["text"]["version"]
            if engine != "dashdom":
                require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version))
            else:
                require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version))
            if engine == "chrome":
                require(version == before["checks"]["chrome"]["text"]["version"])
                require(hashes["chrome"] == before["binary_sha256"]["chrome"])
            checks[engine] = {}
            for name, steps in EXPECTED.items():
                passed = fixed or engine == "chrome" or name == "text"
                checks[engine][name] = dict(version=version, passed=passed, requests=3 if name in DATA else 2,
                                            phase="complete" if passed else next(reversed(steps)))
        require(json.dumps(trial, sort_keys=True) == json.dumps(report(hashes, checks), sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--all-browsers", action="store_true",
                        help="Run or require Chrome, Edge, Firefox and WebKit on the candidate")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    args = parser.parse_args()
    if args.verify:
        if args.binary or args.chrome or args.output:
            parser.error("offline verification accepts only two reports")
        try:
            verify(*(json.loads(path.read_bytes()) for path in args.verify), all_browsers=args.all_browsers)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            parser.error("invalid binary read comparison or mismatched inputs")
        print("Verified identical inputs, text control, Chrome reference and both binary tasks.")
        return 0
    if args.all_browsers and not args.chrome:
        parser.error("--all-browsers requires --chrome PATH for a fresh trial")
    if not args.binary or (args.output and args.output.exists()):
        parser.error("provide a DashDOM binary and choose a new report path")
    binary = args.binary.resolve(strict=True)
    hashes = {"dashdom": digest(binary)}
    checks = {"dashdom": evaluate(lambda *a: asyncio.run(native(binary, *a)))}
    if digest(binary) != hashes["dashdom"]:
        parser.error("DashDOM binary changed")
    if args.chrome:
        from playwright.sync_api import sync_playwright
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = digest(chrome)
        with sync_playwright() as pw:
            for name in (("chrome", *EXTRA) if args.all_browsers else ("chrome",)):
                with launch(pw, name, chrome if name == "chrome" else None) as browser:
                    checks[name] = evaluate(lambda *a: reference(browser, *a))
        if digest(chrome) != hashes["chrome"]:
            parser.error("Chrome binary changed")
    result = report(hashes, checks)
    output = json.dumps(result, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(output)
    else:
        sys.stdout.write(output)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
