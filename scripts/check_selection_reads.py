"""Verify live selection and documentation copy fallbacks on loopback.

python -B scripts/check_selection_reads.py BINARY [--chrome PATH] [--all-browsers] [--output NEW.json]
python -B scripts/check_selection_reads.py --verify BEFORE.json AFTER.json [--all-browsers]
"""

import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_date_reads import EXTRA, INDEX, observe
from check_scheduled_callbacks import digest, launch
from compat.mcp_reads import call
from compat.mdbook import fixture
from compat.soak import Worker


DOCS = Path(__file__).resolve().parents[1] / "docs"
SELECTOR = "#probe"
QUERIES = {"install": "?method=brew", "agents": "?agent=codex"}
COMMANDS = {
    "install": ("brew tap dattadhebe/dashdom https://github.com/DattaDhebe/dashdom.git\n"
                "brew install dattadhebe/dashdom/dashdom"),
    "agents": "codex mcp add dashdom -- dashdom mcp\ncodex mcp get dashdom",
}
TIP = "Copy the selected text with Ctrl+C or ⌘C."
OUTPUT = '<output id="probe">Wait</output>'


def values(*items):
    # Preserve each newline of a multi-line selection across text-only reads.
    return [json.dumps(items, ensure_ascii=False, separators=(",", ":"))]


EXPECTED = {
    "text": {"static": ["Wait"], "scripted": ["G24 07:25 Platform 3"]},
    "partial": {"static": ["Wait"], "scripted": ["G24 07:25 Platform 3 → G24 08:25 Platform 3"]},
    **{name: {"static": ["Wait"], "scripted": values(command), "click": values(command, TIP)}
       for name, command in COMMANDS.items()},
}
BOARD = """<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<p id="board"><span>🚂 G24</span> <b>07:25</b> <i>Platform 3 closes soon</i></p>
""" + OUTPUT + """<script>
const board = document.querySelector("#board"), result = document.querySelector("#probe");
"""
PARTIAL = """
try {
    const range = document.createRange();
    range.setStart(board.firstElementChild.firstChild, 3);
    range.setEnd(board.lastElementChild.firstChild, 10);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    const initial = selection.toString();
    board.querySelector("b").textContent = "08:25";
    const updated = selection.toString();
    if (selection.rangeCount !== 1 || selection.getRangeAt(0).toString() !== updated) throw Error();
    result.textContent = initial + " → " + updated;
} catch { result.textContent = "Unavailable"; }
"""

# Keep the actual application code intact inside a lexical scope. The fake
# clipboard sees only the command the page submitted. No clipboard API on
# the host is called, even in a browser with write permission.
SETUP = """
(() => {
const attempts = [];
const navigator = Object.freeze({clipboard: {writeText(value) {
    attempts.push(value);
    return Promise.reject(new DOMException("Clipboard denied", "NotAllowedError"));
}}});
"""
PROBE = r"""
const probe = document.querySelector("#probe"), copy = document.querySelector("#copy");
const original = copy.onclick, displayed = document.querySelector("#command");
if (typeof original !== "function" || displayed.closest("[hidden]") ||
    attempts.length !== 0 || copy.textContent !== "Copy") throw Error();
probe.textContent = JSON.stringify([displayed.textContent]);
copy.onclick = async function(event) {
    try {
        await original.call(this, event);
        const selection = getSelection();
        // Firefox on Windows uses CRLF for copied lines. Keep Range text exact.
        const text = selection.toString().replace(/\r\n/g, "\n");
        if (attempts.length !== 1 || attempts[0] !== text || displayed.textContent !== text ||
            displayed.closest("[hidden]") || selection.rangeCount !== 1 ||
            selection.getRangeAt(0).toString() !== text || copy.textContent !== "Copy") throw Error();
        probe.textContent = JSON.stringify([text, document.querySelector(FEEDBACK_ID).textContent]);
    } catch { probe.textContent = "Unavailable"; }
    probe.className = "complete";
};
})();
"""


def instrument(name, source):
    if source.count("<script>") != 1 or source.count("</script>") != 1:
        raise ValueError("expected one application script")
    # The install page also reads the platform to choose its default tab.
    # Only that read and the single mocked clipboard call may use navigator.
    platform = "else if (/Mac|Linux/.test(navigator.platform)) method.value = 'unix';"
    if name == "install" and source.count(platform) != 1:
        raise ValueError("expected one platform default")
    remaining = source.replace(platform, "") if name == "install" else source
    if remaining.count("await navigator.clipboard.writeText(") != 1 or remaining.count("navigator.") != 1:
        raise ValueError("expected one clipboard fallback")
    # Inline the decorative icon so native image loading never alters the trace.
    source = source.replace("icons/dashdom.svg", "data:,")
    start, script = source.split("<script>")
    application, end = script.split("</script>")
    setup = SETUP + f'history.replaceState(null, "", "{QUERIES[name]}");\n'
    probe = PROBE.replace("FEEDBACK_ID", '"#feedback"' if name == "agents" else '"#tip"')
    return (start + OUTPUT + "<script>" + setup + application + probe + "</script>" + end).encode()


SOURCES = {name: (DOCS / f"{name}.html").read_text(encoding="utf-8") for name in COMMANDS}
PAGES = {
    "text": (BOARD + 'result.textContent = board.textContent.slice(3, -12);</script>').encode(),
    "partial": (BOARD + PARTIAL + "</script>").encode(),
    **{name: instrument(name, source) for name, source in SOURCES.items()},
}


async def native(binary, origin, name, row):
    url = origin + "/" + INDEX
    proc = await asyncio.create_subprocess_exec(
        binary, "--allow-private-network", "--allow-origin", origin, "mcp",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    worker = Worker(proc, [])
    try:
        row["version"] = await asyncio.wait_for(worker.handshake(), 30)
        for phase, expected in EXPECTED[name].items():
            row["phase"] = phase
            if phase == "click":
                result = await call(worker, "dashdom_click", target={"role": "button", "name": "Copy"})
            else:
                result = await call(worker, "dashdom_navigate", url=url, javascript=phase == "scripted")
            if not result or result["url"] != url + (QUERIES.get(name, "") if phase != "static" else ""):
                return False
            output = await call(worker, "dashdom_extract", selector=SELECTOR, text_only=True)
            if not output or not observe(row, output["texts"], expected):
                return False
        return True
    finally:
        if not await worker.close():
            raise RuntimeError("MCP shutdown failed")


def reference(browser, origin, name, row):
    url = origin + "/" + INDEX
    row["version"] = browser.version
    errors = []

    def intercept(route):
        if route.request.method == "GET" and route.request.url == url:
            route.continue_()
        else:
            errors.append("network")
            route.abort()

    steps = EXPECTED[name]
    for phase in ("static", "scripted"):
        row["phase"] = phase
        with browser.new_context(java_script_enabled=phase == "scripted", service_workers="block",
                                 accept_downloads=False) as context:
            context.route("**/*", intercept)
            tab = context.new_page()
            tab.on("pageerror", lambda _: errors.append("javascript"))
            tab.set_default_timeout(5000)
            response = tab.goto(url)
            expected_url = url + (QUERIES.get(name, "") if phase == "scripted" else "")
            if not response or response.status != 200 or tab.url != expected_url:
                return False
            output = tab.locator(SELECTOR)
            if not observe(row, output.all_text_contents(), steps[phase]):
                return False
            if phase == "scripted" and "click" in steps:
                row["phase"] = "click"
                tab.locator("#copy").click()
                tab.locator("#probe.complete").wait_for(state="attached")
                if tab.url != expected_url or not observe(row, output.all_text_contents(), steps["click"]):
                    return False
    return not errors


def evaluate(reader):
    checks = {}
    for name, steps in EXPECTED.items():
        row = checks[name] = dict(phase="startup", passed=False, observations=0)
        with fixture({INDEX: PAGES[name]}) as (origin, trace):
            try:
                passed = reader(origin, name, row)
            except Exception:
                passed = False
                row["error"] = "adapter"
        if trace != [INDEX, INDEX]:
            row["phase"] = "requests"
        elif passed and row["observations"] == len(steps):
            row.update(phase="complete", passed=True)
        row["requests"] = len(trace)
    return checks


def fingerprints():
    return {"source_sha256": {name: sha256(text.encode()).hexdigest() for name, text in SOURCES.items()},
            "page_sha256": {name: sha256(page).hexdigest() for name, page in PAGES.items()}}


# Exact evidence for the original setup pages. A later release can update
# its download links without changing the archived pair being checked.
ARCHIVE = {
    "source_sha256": {
        "install": "a93430fde04786ad17c0aa20a031f08a68ffcc6fbad0a633e4456d149641cbf5",
        "agents": "b3f11726a405fb2b2194f07dbb78be6db7f49e751236b57078dac87bd3bcd028",
    },
    "page_sha256": {
        "text": "17d82da97c5ff9bcc3a7f171f09c09126e75710e463268b8baecc8857670bfee",
        "partial": "62b783b092276d816823a55695fdf90376245a0fbb48836689435e085ae47ed9",
        "install": "d723553824f8acc0dbe1c68a248343462de6c88c853fa4b0db70db3dff134c21",
        "agents": "11db0d0acc77ea283fb36d089fb30b722bed301730d3d2158a5fd83f22fc65ba",
    },
}


def report(hashes, checks, inputs=None):
    counts = {engine: sum(row["passed"] for row in rows.values()) for engine, rows in checks.items()}
    return dict(mode="selection_reads_loopback", public_corpus_credit=0,
                **(inputs or fingerprints()),
                expected_sha256=sha256(json.dumps(EXPECTED, sort_keys=True).encode()).hexdigest(),
                binary_sha256=hashes, checks=checks, passed_tasks=counts, tasks=len(EXPECTED),
                passed=all(count == len(EXPECTED) for count in counts.values()))


def verify(before, after, all_browsers=False):
    """Both builds must use the same complete control and setup pages."""
    def require(condition):
        if not condition:
            raise ValueError("invalid selection comparison")

    inputs = {key: before[key] for key in ("source_sha256", "page_sha256")}
    require(inputs == fingerprints() or inputs == ARCHIVE)
    require(before["binary_sha256"]["dashdom"] != after["binary_sha256"]["dashdom"])
    for trial, fixed in ((before, False), (after, True)):
        hashes = trial["binary_sha256"]
        require(set(hashes) == {"dashdom", "chrome"} or (fixed and set(hashes) == {"dashdom"}))
        require(len(set(hashes.values())) == len(hashes))
        require(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes.values()))
        extra = set(trial["checks"]) - set(hashes)
        if extra or all_browsers:
            require(extra == set(EXTRA) and "chrome" in hashes)
        checks = {}
        for engine in (*hashes, *extra):
            version = trial["checks"][engine]["text"]["version"]
            if engine == "dashdom":
                require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version))
            else:
                require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version))
                if engine in before["checks"]:
                    require(version == before["checks"][engine]["text"]["version"])
            if engine == "chrome":
                require(hashes["chrome"] == before["binary_sha256"]["chrome"])
            checks[engine] = {}
            for name, steps in EXPECTED.items():
                passed = fixed or engine != "dashdom" or name == "text"
                row = checks[engine][name] = dict(version=version, passed=passed, requests=2,
                                                  observations=len(steps), phase="complete")
                if not passed:
                    row.update(phase="click" if name in COMMANDS else "scripted", error="unavailable")
        require(json.dumps(trial, sort_keys=True) == json.dumps(report(hashes, checks, inputs), sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--all-browsers", action="store_true",
                        help="Run or require Chrome, Edge, Firefox and WebKit on both builds")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    args = parser.parse_args()
    if args.verify:
        if args.binary or args.chrome or args.output:
            parser.error("offline verification accepts only two reports")
        try:
            verify(*(json.loads(path.read_bytes()) for path in args.verify), all_browsers=args.all_browsers)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            parser.error("invalid selection comparison or mismatched inputs")
        print("Verified text, nested selection, setup copy fallbacks and identical inputs.")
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
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = digest(chrome)
        from playwright.sync_api import sync_playwright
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
