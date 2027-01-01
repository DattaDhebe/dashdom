"""Compare UTC and localized departures over loopback, without public-corpus credit.

python -B scripts/check_date_reads.py BINARY [--chrome PATH] [--all-browsers] [--output NEW.json]
python -B scripts/check_date_reads.py --verify BEFORE.json AFTER.json [--all-browsers]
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
from check_scheduled_callbacks import digest, launch
from compat.mcp_reads import call
from compat.mdbook import fixture
from compat.soak import Worker


EXTRA = ("edge", "firefox", "webkit")
INDEX, SELECTOR, BUTTON = "index.html", "button, output", "Show London time"
ISO = "2026-07-01T07:25:00.000Z"
SCRIPTS = {
    "utc": "return departure.toISOString();",
    "new_york": """
    const clock = new Intl.DateTimeFormat("en-US", {
        timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    });
    function localTime(instant) {
        const fields = {};
        for (const part of clock.formatToParts(instant)) fields[part.type] = part.value;
        return fields.hour + ":" + fields.minute;
    }
    const start = Date.UTC(2026, 2, 8, 6, 59);
    return localTime(start) + " → " + localTime(start + 60000);
""",
    "tokyo": """
    return new Intl.DateTimeFormat("ja-JP", {
        timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    }).format(departure);
""",
    "london": """
    return new Intl.DateTimeFormat("en-GB", {
        timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hourCycle: "h23"
    }).format(departure);
""",
    "weekday": """
    const clock = Intl.DateTimeFormat("ja-JP", {
        timeZone: "Asia/Tokyo", weekday: "short", year: "numeric", month: "numeric", day: "numeric",
        hour: "numeric", minute: "numeric", second: "numeric"
    });
    return clock.format(Date.UTC(2026, 5, 30, 20, 5, 9));
""",
}
EXPECTED = {
    "utc": {"static": ["Wait"], "scripted": [ISO]},
    "new_york": {"static": ["Wait"], "scripted": ["01:59 → 03:00"]},
    "tokyo": {"static": ["Wait"], "scripted": ["2026/07/01 16:25"]},
    "london": {"static": [BUTTON, "Wait"], "scripted": [BUTTON, ISO],
               "click": [BUTTON, "01/07/2026, 08:25"]},
    "weekday": {"static": ["Wait"], "scripted": ["2026/7/1(水) 5:05:09"]},
}


def page(name):
    button = f"<button>{BUTTON}</button>" if name == "london" else ""
    begin = ('output.textContent = departure.toISOString(); document.querySelector("button").onclick = read;'
             if button else "read();")
    return ("""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
""" + button + """<output>Wait</output><script>
const departure = new Date(Date.UTC(2026, 6, 1, 7, 25));
const output = document.querySelector("output");
function localDeparture() {
""" + SCRIPTS[name] + """
}
function read() {
    try { output.textContent = localDeparture(); }
    catch { output.textContent = "Unavailable"; }
}
""" + begin + "</script>").encode()


PAGES = {name: page(name) for name in SCRIPTS}


def observe(row, texts, expected):
    """Record an actual read separately from a navigation or adapter failure."""
    row["observations"] += 1
    if texts == expected:
        return True
    if texts == [*expected[:-1], "Unavailable"]:
        row["error"] = "unavailable"
    return False


async def native(binary, origin, steps, row):
    url = origin + "/" + INDEX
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
            output = await call(worker, "dashdom_extract", selector=SELECTOR, text_only=True)
            if not output or not observe(row, output["texts"], expected):
                return False
        return True
    finally:
        if not await worker.close():
            raise RuntimeError("MCP shutdown failed")


def reference(browser, origin, steps, row):
    url = origin + "/" + INDEX
    row["version"] = browser.version
    errors = []

    def intercept(route):
        if route.request.method == "GET" and route.request.url == url:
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
            if not response or response.status != 200 or tab.url != url:
                return False
            values = tab.locator(SELECTOR)
            if not observe(row, values.all_text_contents(), steps[phase]):
                return False
            if phase == "scripted" and "click" in steps:
                row["phase"] = "click"
                tab.get_by_role("button", name=BUTTON, exact=True).click()
                if tab.url != url or not observe(row, values.all_text_contents(), steps["click"]):
                    return False
    return not errors


def evaluate(reader):
    checks = {}
    for name, steps in EXPECTED.items():
        row = checks[name] = dict(phase="startup", passed=False, observations=0)
        with fixture({INDEX: PAGES[name]}) as (origin, trace):
            try:
                passed = reader(origin, steps, row)
            except Exception:
                passed = False
                row["error"] = "adapter"
        if trace != [INDEX, INDEX]:
            row["phase"] = "requests"
        elif passed and row["observations"] == len(steps):
            row.update(phase="complete", passed=True)
        row["requests"] = len(trace)
    return checks


def report(hashes, checks):
    counts = {engine: sum(row["passed"] for row in rows.values()) for engine, rows in checks.items()}
    return dict(mode="date_reads_loopback", public_corpus_credit=0,
                page_sha256={name: sha256(page).hexdigest() for name, page in PAGES.items()},
                expected_sha256=sha256(json.dumps(EXPECTED, sort_keys=True).encode()).hexdigest(),
                binary_sha256=hashes, checks=checks, passed_tasks=counts, tasks=len(EXPECTED),
                passed=all(count == len(EXPECTED) for count in counts.values()))


def verify(before, after, all_browsers=False):
    """Require the UTC control and four distinct repairs against local browser readings."""
    def require(condition):
        if not condition:
            raise ValueError("invalid date read comparison")

    require(before["binary_sha256"]["dashdom"] != after["binary_sha256"]["dashdom"])
    for trial, fixed in ((before, False), (after, True)):
        hashes = trial["binary_sha256"]
        require(set(hashes) == {"dashdom", "chrome"} or (fixed and set(hashes) == {"dashdom"}))
        require(len(set(hashes.values())) == len(hashes))
        require(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes.values()))
        # Playwright reports versions for browsers selected by channel or installation.
        extra = set(trial["checks"]) - set(hashes)
        if extra or (all_browsers and fixed):
            require(extra == set(EXTRA) and "chrome" in hashes)
        checks = {}
        for engine in (*hashes, *extra):
            version = trial["checks"][engine]["utc"]["version"]
            if engine == "dashdom":
                require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version))
            else:
                require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version))
                if engine in before["checks"]:
                    require(version == before["checks"][engine]["utc"]["version"])
            if engine == "chrome":
                require(hashes["chrome"] == before["binary_sha256"]["chrome"])
            checks[engine] = {}
            for name, steps in EXPECTED.items():
                passed = fixed or engine != "dashdom" or name == "utc"
                row = checks[engine][name] = dict(version=version, passed=passed, requests=2,
                                                  observations=len(steps), phase="complete")
                if not passed:
                    row.update(phase=next(reversed(steps)), error="unavailable")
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
            parser.error("invalid date read comparison or mismatched inputs")
        print("Verified identical dates, UTC control, Chrome reference and four localized reads.")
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
