"""Check interval and animation-frame workflows over loopback (Python 3.11+).

python -B scripts/check_scheduled_callbacks.py --dashdom target/release/dashdom
Add --browser chrome --chrome PATH or --browser edge, firefox or webkit with
local Playwright. Use --output NEW.json to retain a redacted trial.
"""

import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from compat import recovery


ENGINES = ("chrome", "edge", "firefox", "webkit")
IDLE_MS = 80
PRIVATE = "private progress detail"
ANSWER = "G24 at 08:25 on platform 3"

# The selected train changes twice. The final answer is absent from the
# original markup, even inside its script. No wall-clock deadline is scored.
START = """
<script>
(() => {
    const main = document.querySelector("main");
    function finish(text) { main.textContent = text; main.id = "done"; }
    if (typeof performance === "undefined" || typeof performance.now !== "function")
        return finish("Missing clock");
    const start = performance.now();
    const trains = [["C72", "09:10", 1], ["R15", "08:55", 4], ["G24", "08:25", 3]];
    const label = train => train[0] + " at " + train[1] + " on platform " + train[2];
"""

SCAN = """
    if (typeof setInterval !== "function" || typeof clearInterval !== "function")
        return finish("Missing interval");
    let index = 0, best, previous = start;
    const poll = setInterval(() => {
        const now = performance.now();
        if (index >= trains.length || !Number.isFinite(now) || now < previous) {
            clearInterval(poll);
            return finish("Bad tick");
        }
        previous = now;
        const train = trains[index++];
        if (!best || train[1] < best[1]) best = train;
        main.textContent = "Checked " + index + " departures";
        if (index === 2) { /* progress hook */ }
        if (index === trains.length) {
            clearInterval(poll);
            if (!(now > start)) return finish("Stopped clock");
            present(best);
        }
    }, 16);
"""

FRAMES = """
    function present(train) {
        if (typeof requestAnimationFrame !== "function" || typeof cancelAnimationFrame !== "function")
            return finish("Missing frames");
        let stale = false, stamp, preview;
        const old = requestAnimationFrame(() => { stale = true; });
        cancelAnimationFrame(old);
        requestAnimationFrame(time => {
            stamp = time;
            preview = label(train);
        });
        requestAnimationFrame(time => {
            if (stamp !== time || !Number.isFinite(time) || time < 0)
                return finish("Unbatched update");
            requestAnimationFrame(next => {
                const now = performance.now();
                if (stale || !Number.isFinite(next) || next <= time || !Number.isFinite(now) || now <= start)
                    return finish("Stale update");
                finish(preview);
            });
        });
    }
"""


def case(script, throwing=False):
    if throwing:
        script = script.replace("/* progress hook */", f'throw new TypeError("{PRIVATE}");')
    return recovery.case(START + script + "})();\n</script>", ANSWER, strict_failure=throwing,
                         exceptions=int(throwing))


CASES = {
    "interval": case("function present(train) { finish(label(train)); }" + SCAN),
    "frames": case(FRAMES + "present(trains[2]);"),
    "timetable": case(FRAMES + SCAN),
    "throwing": case(FRAMES + SCAN, throwing=True),
}


def native(binary, origin, test, mode, row):
    recover = mode == "recover"
    url = origin + recovery.PAGE
    command = [binary, "--allow-private-network", "--allow-origin", origin, "crawl", url,
               "--javascript", "--compare-static", "--extract", "main", "--limit", "1",
               "--max-pages", "1", "--max-depth", "0", "--concurrency", "1", "--delay-ms", "0",
               "--max-subrequests", "0", "--wait-for", "main#done", "--idle-ms", str(IDLE_MS)]
    if recover:
        command.append("--recover-scripts")
    proc = subprocess.run(command, capture_output=True, timeout=15,
                          env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    if PRIVATE.encode() in proc.stdout or PRIVATE.encode() in proc.stderr:
        return "redaction"
    if proc.returncode:
        return "process"
    report = json.loads(proc.stdout)
    page, = report["pages"]
    if page["url"] != url or page["status"] != 200:
        return "navigation"
    if report["javascript"] != dict(subrequests=0, blocked_by_robots=0, over_budget=0):
        return "request_budget"
    control = page["control"]
    row["control"] = control["texts"] == ["Wait"] and control["script_candidates"] == 1
    if not row["control"] or control["initialized"] is not True:
        return "control"
    if recover:
        count = page["script_issues"]["exceptions"]
        if type(count) is not int or not 0 <= count <= 64:
            return "diagnostics"
        row["exceptions"] = count
    elif "script_issues" in page:
        return "diagnostics"
    if page.get("error"):
        return "javascript" if page["error"] == "javascript" and "texts" not in page else "read_failed"
    if page.get("texts") != [ANSWER]:
        for reason in ("clock", "interval", "frames"):
            if page.get("texts") == [f"Missing {reason}"]:
                return f"missing_{reason}"
        return "output"
    if recover and page["script_issues"] != test["issues"]:
        return "diagnostics"
    return "exact"


def reference(browser, origin, test, mode, row):
    scripted = mode == "scripted"
    blocked, errors = [], []

    def intercept(route):
        if recovery.permitted(origin, None, route.request):
            route.continue_()
        else:
            blocked.append(True)
            route.abort()

    with browser.new_context(java_script_enabled=scripted, service_workers="block",
                             accept_downloads=False) as context:
        context.route("**/*", intercept)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(error.name == "TypeError" and error.message == PRIVATE))
        page.set_default_timeout(5000)
        response = page.goto(origin + recovery.PAGE)
        if scripted:
            page.locator("main#done").wait_for(state="attached")
            page.wait_for_timeout(IDLE_MS)
        if not response or response.status != 200 or page.url != origin + recovery.PAGE or blocked:
            return "navigation"
        if page.locator("main").all_text_contents() != [ANSWER if scripted else "Wait"]:
            return "output"
    row["exceptions"] = len(errors)
    if errors != ([True] if scripted and test["strict_failure"] else []):
        return "diagnostics"
    return "exact" if scripted else "absent"


def attempt(reader, engine, test, mode):
    requests = [recovery.PAGE]
    if reader is native:
        requests.insert(0, recovery.ROBOTS)
    expected = "absent" if mode == "static" else "exact"
    if mode == "strict" and test["strict_failure"]:
        expected = "javascript"
    row = {}
    with recovery.fixture(test) as (origin, trace):
        try:
            outcome = reader(engine, origin, test, mode, row)
        except Exception:
            outcome = "adapter"
    if trace != requests:
        outcome = "requests"
    return dict(**row, result=outcome, requests=len(trace), passed=outcome == expected)


def evaluate(reader, engine):
    modes = ("strict", "recover") if reader is native else ("static", "scripted")
    return {name: {mode: attempt(reader, engine, test, mode) for mode in modes}
            for name, test in CASES.items()}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def launch(pw, name, path):
    if name in ("firefox", "webkit"):
        return recovery.launch(pw, name, path)
    options = {"executable_path": path.resolve(strict=True)} if path else {
        "channel": "msedge" if name == "edge" else "chrome"
    }
    return pw.chromium.launch(chromium_sandbox=True, timeout=15000, **options, args=[
        "--disable-background-networking", "--no-proxy-server",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", action="append", choices=ENGINES, default=[])
    for name in ENGINES:
        parser.add_argument("--" + name, type=Path, help=f"Executable override for --browser {name}")
    parser.add_argument("--output", type=Path, help="Write a new report instead of printing JSON")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("choose a new report path")
    binary = args.dashdom.resolve(strict=True)
    hashes = {"dashdom": digest(binary)}
    version = subprocess.check_output([binary, "--version"], timeout=15, stderr=subprocess.PIPE).decode().strip()
    if not re.fullmatch(r"dashdom \d+\.\d+\.\d+", version):
        parser.error("unsupported version format")
    versions = {"dashdom": version}
    checks = {"dashdom": evaluate(native, binary)}
    if digest(binary) != hashes["dashdom"]:
        parser.error("DashDOM binary changed")
    if args.browser:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for name in dict.fromkeys(args.browser):
                path = getattr(args, name)
                if path is None and name in ("firefox", "webkit"):
                    path = Path(getattr(pw, name).executable_path)
                if path:
                    hashes[name] = digest(path)
                with launch(pw, name, path) as browser:
                    versions[name] = browser.version
                    checks[name] = evaluate(reference, browser)
    passed = all(row["passed"] for runs in checks.values() for modes in runs.values() for row in modes.values())
    report = dict(mode="scheduled_callbacks_loopback", public_corpus_credit=0, idle_ms=IDLE_MS,
                  page_sha256={name: sha256(case["html"].encode()).hexdigest() for name, case in CASES.items()},
                  binary_sha256=hashes, versions=versions, checks=checks, passed=passed)
    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(output)
    else:
        sys.stdout.write(output)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
