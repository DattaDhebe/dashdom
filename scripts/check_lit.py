"""Run unmodified lit-html against a local DashDOM MCP worker and optional Chrome.

Run npm pack --ignore-scripts lit-html@3.3.3 in the archive directory first.
python -B scripts/check_lit.py BINARY DIRECTORY [--chrome PATH] [--output NEW.json]
Compare two saved runs offline with --verify BEFORE.json AFTER.json.
Add --declarative to both commands to exercise a server-provided shadow tree.
"""

import argparse
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_scheduled_callbacks import digest, launch
from compat.mcp_reads import call
from compat.mdbook import fixture
from compat.soak import Worker


VERSION = "3.3.3"
ARCHIVE = "ae004138a6327c362fee8e48db2a8ee9619a6ca3014c802857395e6ac447a0eb"
RUNTIME = "b878e7f95dec8a9b6e9b217faca6b6a11bad82ebc44c0caa77419ed83edd81f2"
INDEX, SCRIPT = "index.html", "lit-html.js"
SELECTOR, BUTTON = "button, output", "Add seat"
START = b"""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<main><output>Wait</output></main>
<script type="module">
import {html, render} from "./lit-html.js";
const board = document.querySelector("main"), train = "G24";
board.replaceChildren();
"""
PAGES = {
    "render": START + b"""
const platform = 3;
render(html`<output>${train} on platform ${platform}</output>`, board);
</script>""",
    "click": START + b"""
let seats = 1;
function draw() {
    render(html`<button type="button" @click=${add}>Add seat</button><output>${train} seats: ${seats}</output>`, board);
}
function add(event) {
    const button = board.querySelector("button"), summary = board.querySelector("output");
    seats++;
    draw();
    if (event.currentTarget !== button || button !== board.querySelector("button") ||
        summary !== board.querySelector("output")) board.textContent = "Replaced";
}
draw();
</script>""",
}
EXPECTED = {
    "render": {"static": ["Wait"], "scripted": ["G24 on platform 3"]},
    "click": {"static": ["Wait"], "scripted": [BUTTON, "G24 seats: 1"], "click": [BUTTON, "G24 seats: 2"]},
}


# The control stays in the light DOM. A named slot receives the composed
# click, and only the component publishes its rendered summary to the agent.
SHADOW_PAGES = {
    "upgrade": b"""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<main><x-reservation><template shadowrootmode="open"><slot name="action"></slot>
<b>G24</b><div data-seats="1"></div></template><button type="button" slot="action">Add seat</button>
<output>Wait</output></x-reservation></main>
<script type="module">
import {html, render} from "./lit-html.js";
customElements.define("x-reservation", class extends HTMLElement {
    connectedCallback() {
        const tree = this.shadowRoot;
        const action = tree.querySelector("slot"), route = tree.querySelector("b");
        const board = tree.querySelector("div"), output = this.querySelector("output");
        let seats = Number(board.dataset.seats), original;
        function draw() {
            render(html`<strong>${route.textContent} seats: ${seats}</strong>`, board);
            const line = board.querySelector("strong");
            if (original && line !== original) throw Error("Replaced summary");
            original = line;
            output.textContent = line.textContent;
        }
        action.addEventListener("click", event => {
            if (event.target !== action.assignedElements()[0]) return;
            seats++;
            draw();
        });
        draw();
    }
});
</script>""",
}
EXPECTED["upgrade"] = {"static": [BUTTON, "Wait"], "scripted": [BUTTON, "G24 seats: 1"],
                       "click": [BUTTON, "G24 seats: 2"]}


def runtime(directory):
    data = (directory / f"lit-html-{VERSION}.tgz").read_bytes()
    if sha256(data).hexdigest() != ARCHIVE:
        raise ValueError("Expected the original lit-html npm archive")
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        script = archive.extractfile("package/" + SCRIPT).read()
    if sha256(script).hexdigest() != RUNTIME:
        raise ValueError("Unexpected lit-html runtime")
    return script


async def native(binary, origin, steps, row):
    proc = await asyncio.create_subprocess_exec(
        binary, "--allow-private-network", "--allow-origin", origin, "mcp",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    worker = Worker(proc, [])
    url = origin + "/" + INDEX
    try:
        row["version"] = await asyncio.wait_for(worker.handshake(), 30)
        for phase, expected in steps.items():
            row["phase"] = phase
            if phase == "click":
                page = await call(worker, "dashdom_click", target={"role": "button", "name": BUTTON})
            else:
                page = await call(worker, "dashdom_navigate", url=url, javascript=phase == "scripted")
            if not page or page["url"] != url:
                return False
            output = await call(worker, "dashdom_extract", selector=SELECTOR, text_only=True)
            if not output or output["texts"] != expected:
                return False
        return True
    finally:
        if not await worker.close():
            raise RuntimeError("MCP shutdown failed")


def reference(browser, origin, steps, row):
    row["version"] = browser.version
    url = origin + "/" + INDEX
    errors = []

    def intercept(route):
        if route.request.method == "GET" and route.request.url in (url, origin + "/" + SCRIPT):
            route.continue_()
        else:
            errors.append("network")
            route.abort()

    for phase in ("static", "scripted"):
        row["phase"] = phase
        with browser.new_context(java_script_enabled=phase == "scripted", service_workers="block",
                                 accept_downloads=False) as context:
            context.route("**/*", intercept)
            page = context.new_page()
            page.on("pageerror", lambda _: errors.append("javascript"))
            page.set_default_timeout(5000)
            response = page.goto(url)
            values = page.locator(SELECTOR)
            if not response or response.status != 200 or page.url != url or values.all_text_contents() != steps[phase]:
                return False
            if phase == "scripted" and "click" in steps:
                row["phase"] = "click"
                page.get_by_role("button", name=BUTTON, exact=True).click()
                if page.url != url or values.all_text_contents() != steps["click"]:
                    return False
    return not errors


def evaluate(script, reader, pages=PAGES):
    checks = {}
    for name, page in pages.items():
        row = checks[name] = dict(phase="startup", passed=False)
        with fixture({INDEX: page, SCRIPT: script}) as (origin, trace):
            try:
                passed = reader(origin, EXPECTED[name], row)
            except Exception:
                passed = False
                row["error"] = "adapter"
        if trace != [INDEX, INDEX, SCRIPT]:
            row["phase"] = "requests"
        elif passed:
            row.update(phase="complete", passed=True)
        row["requests"] = len(trace)
    return checks


def source_pins(pages=PAGES):
    # The pages include the original inline module sources. No build step.
    return dict(page_sha256={name: sha256(page).hexdigest() for name, page in pages.items()},
                archives_sha256={VERSION: ARCHIVE}, runtime_sha256=RUNTIME)


def verify(before, after, declarative=False):
    """Check identical inputs and a Chrome control without running browsers."""
    def require(condition):
        if not condition:
            raise ValueError("invalid Lit comparison")

    pages = SHADOW_PAGES if declarative else PAGES
    mode = "lit_shadow_loopback" if declarative else "lit_html_loopback"
    first = next(iter(pages))
    require(before["binary_sha256"]["dashdom"] != after["binary_sha256"]["dashdom"])
    for report, fixed in ((before, False), (after, True)):
        require(report.get("mode") == mode)
        hashes = report["binary_sha256"]
        engines = set(hashes)
        require(engines == {"dashdom", "chrome"} or (fixed and engines == {"dashdom"}))
        require(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes.values()))
        expected = {}
        for engine in engines:
            require(report["checks"][engine].keys() == pages.keys())
            version = report["checks"][engine][first]["version"]
            if engine == "chrome":
                require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version))
                require(version == before["checks"]["chrome"][first]["version"])
                require(hashes[engine] == before["binary_sha256"][engine])
            else:
                require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version))
            passed = fixed or engine == "chrome"
            expected[engine] = {name: dict(version=version, phase="complete" if passed else "scripted",
                                         passed=passed, requests=3) for name in pages}
        trial = dict(mode=mode, public_corpus_credit=0, binary_sha256=hashes,
                     checks=expected, passed=fixed, **source_pins(pages))
        # Compare JSON types too, so 0 cannot substitute for false.
        require(json.dumps(report, sort_keys=True) == json.dumps(trial, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("archives", type=Path, nargs="?")
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--declarative", action="store_true", help="Exercise Lit inside a parsed shadow root")
    parser.add_argument("--output", type=Path, help="Write a new JSON report instead of stdout")
    parser.add_argument("--verify", type=Path, nargs=2, metavar=("BEFORE", "AFTER"),
                        help="Validate paired reports offline with a Chrome control")
    args = parser.parse_args()
    pages = SHADOW_PAGES if args.declarative else PAGES
    if args.verify:
        if args.binary or args.archives or args.chrome or args.output:
            parser.error("offline verification accepts only two reports")
        try:
            verify(*(json.loads(path.read_bytes()) for path in args.verify), declarative=args.declarative)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            parser.error("invalid Lit comparison or mismatched inputs")
        print("Verified identical Lit sources, Chrome control and all candidate tasks.")
        return 0
    if not args.binary or not args.archives:
        parser.error("provide a DashDOM binary and archive directory or --verify BEFORE AFTER")
    if args.output and args.output.exists():
        parser.error("choose a new report path")
    script = runtime(args.archives)
    binary = args.binary.resolve(strict=True)
    hashes = {"dashdom": digest(binary)}
    checks = {"dashdom": evaluate(script, lambda *a: asyncio.run(native(binary, *a)), pages)}
    if digest(binary) != hashes["dashdom"]:
        parser.error("DashDOM binary changed")
    if args.chrome:
        from playwright.sync_api import sync_playwright
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = digest(chrome)
        with sync_playwright() as pw, launch(pw, "chrome", chrome) as browser:
            checks["chrome"] = evaluate(script, lambda *a: reference(browser, *a), pages)
        if digest(chrome) != hashes["chrome"]:
            parser.error("Chrome binary changed")
    passed = all(row["passed"] for engine in checks.values() for row in engine.values())
    mode = "lit_shadow_loopback" if args.declarative else "lit_html_loopback"
    report = dict(mode=mode, public_corpus_credit=0, **source_pins(pages),
                  binary_sha256=hashes, checks=checks, passed=passed)
    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(output)
    else:
        sys.stdout.write(output)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
