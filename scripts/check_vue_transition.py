"""Check a real Vue 3.5.13 Transition over loopback, including a no-CSS control.

python -B scripts/check_vue_transition.py target/release/dashdom target/framework-lab
Use the original vue-3.5.13.tgz from check_frameworks.py. Optional --chrome PATH
uses local Playwright. --output NEW.json retains a redacted trial even on failure.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_frameworks as frameworks
from check_scheduled_callbacks import digest, launch
from compat import recovery


VERSION = "3.5.13"
SCRIPT = "/vue.runtime.global.prod.js"
ANSWER = "G24 on platform 3"
IDLE_MS = 80

# Vue's production runtime schedules two nested frames before starting its
# explicit-duration timer. It needs no stylesheet, layout or computed style.
PAGE = """<script src="/vue.runtime.global.prod.js"></script>
<script>
const {createApp, h, Transition, ref, onMounted} = Vue;
const css = true;
createApp({
    setup() {
        const visible = ref(false), status = ref("Checking");
        const train = "G24", platform = 3;
        let entered = false, completed = 0;
        onMounted(() => { visible.value = true; });
        function onEnter(el) {
            entered = el.classList.contains("v-enter-active") === css;
        }
        function onAfterEnter(el) {
            completed++;
            // A cancelled stale update must not run before the next timer.
            const stale = setTimeout(() => { status.value = "Outdated"; }, 0);
            clearTimeout(stale);
            setTimeout(() => {
                const clean = ["v-enter-from", "v-enter-active", "v-enter-to"]
                    .every(name => !el.classList.contains(name));
                if (entered && completed === 1 && clean && el.textContent === "Checking"
                        && status.value === "Checking") {
                    status.value = train + " on platform " + platform;
                } else {
                    status.value = "Incomplete";
                }
                document.querySelector("main").id = "done";
            }, 10);
        }
        return () => h(Transition, {css, duration: 16, onEnter, onAfterEnter}, {
            default: () => visible.value ? h("p", status.value) : null
        });
    }
}).mount("main");
</script>"""
CASES = {
    "control": recovery.case(PAGE.replace("const css = true;", "const css = false;"), ANSWER, script=SCRIPT),
    "transition": recovery.case(PAGE, ANSWER, script=SCRIPT),
}


def runtime(directory):
    # Reuse the immutable archive check and take just the unmodified runtime.
    (archive, member, archive_hash), = frameworks.RUNTIMES["vue"]
    if (archive, member) != (f"vue-{VERSION}.tgz", "dist" + SCRIPT):
        raise ValueError("unexpected Vue version or runtime")
    mime, script = frameworks.routes_for("vue", directory)[SCRIPT]
    return (200, mime, script.decode()), archive_hash, sha256(script).hexdigest()


def native(binary, origin, mode, row):
    url = origin + recovery.PAGE
    command = [binary, "--allow-private-network", "--allow-origin", origin, "crawl", url,
               "--javascript", "--compare-static", "--extract", "main", "--limit", "1",
               "--max-pages", "1", "--max-depth", "0", "--delay-ms", "0", "--concurrency", "1",
               "--max-subrequests", "1", "--idle-ms", str(IDLE_MS), "--wait-for", "main#done"]
    if mode == "recover":
        command.append("--recover-scripts")
    proc = subprocess.run(command, capture_output=True, timeout=45,
                          env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    if proc.returncode:
        return "process"
    report = json.loads(proc.stdout)
    page, = report["pages"]
    if page["url"] != url or page["status"] != 200:
        return "navigation"
    if report["javascript"] != dict(subrequests=1, blocked_by_robots=0, over_budget=0):
        return "request_budget"
    control = page["control"]
    row["control"] = (control["texts"] == ["Wait"] and control["script_candidates"] == 2
                      and control["initialized"] is True)
    if not row["control"]:
        return "control"
    if mode == "recover":
        issues = page["script_issues"]
        if any(type(v) is not int for v in issues.values()) or issues != dict(
                exceptions=0, failed_sources=0, blocked_sources=0):
            return "diagnostics"
        row["exceptions"] = 0
    elif "script_issues" in page:
        return "diagnostics"
    if page.get("error"):
        return "timeout" if page["error"] == "timeout" and "texts" not in page else "read_failed"
    return "exact" if page.get("texts") == [ANSWER] else "output"


def reference(browser, origin, mode, row):
    scripted = mode == "scripted"
    blocked, errors = [], []

    def intercept(route):
        if recovery.permitted(origin, SCRIPT if scripted else None, route.request):
            route.continue_()
        else:
            blocked.append(True)
            route.abort()

    with browser.new_context(java_script_enabled=scripted, service_workers="block",
                             accept_downloads=False) as context:
        context.route("**/*", intercept)
        page = context.new_page()
        page.on("pageerror", lambda _: errors.append(True))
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
    if errors:
        return "diagnostics"
    return "exact" if scripted else "absent"


def attempt(reader, engine, test, mode):
    requests = [recovery.PAGE]
    if reader is native:
        requests.insert(0, recovery.ROBOTS)
    if mode != "static":
        requests.append(SCRIPT)
    row = {}
    with recovery.fixture(test) as (origin, trace):
        try:
            outcome = reader(engine, origin, mode, row)
        except Exception:
            outcome = "adapter"
    if trace != requests:
        outcome = "requests"
    expected = "absent" if mode == "static" else "exact"
    return dict(**row, result=outcome, requests=len(trace), passed=outcome == expected)


def evaluate(reader, engine, resource):
    modes = ("strict", "recover") if reader is native else ("static", "scripted")
    recovery.RESOURCES[SCRIPT] = resource
    try:
        return {name: {mode: attempt(reader, engine, test, mode) for mode in modes}
                for name, test in CASES.items()}
    finally:
        del recovery.RESOURCES[SCRIPT]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("archives", type=Path)
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--output", type=Path, help="Write a new report instead of printing JSON")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("choose a new report path")
    resource, archive_hash, script_hash = runtime(args.archives)
    binary = args.binary.resolve(strict=True)
    hashes = {"dashdom": digest(binary)}
    version = subprocess.check_output([binary, "--version"], timeout=15, stderr=subprocess.PIPE).decode().strip()
    if not re.fullmatch(r"dashdom \d+\.\d+\.\d+", version):
        parser.error("unsupported version format")
    versions = {"dashdom": version, "vue": VERSION}
    checks = {"dashdom": evaluate(native, binary, resource)}
    if digest(binary) != hashes["dashdom"]:
        parser.error("DashDOM binary changed")
    if args.chrome:
        from playwright.sync_api import sync_playwright
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = digest(chrome)
        with sync_playwright() as pw, launch(pw, "chrome", chrome) as browser:
            versions["chrome"] = browser.version
            checks["chrome"] = evaluate(reference, browser, resource)
        if digest(chrome) != hashes["chrome"]:
            parser.error("Chrome binary changed")
    passed = all(row["passed"] for runs in checks.values() for modes in runs.values() for row in modes.values())
    report = dict(mode="vue_transition_loopback", public_corpus_credit=0, idle_ms=IDLE_MS,
                  page_sha256={name: sha256(case["html"].encode()).hexdigest() for name, case in CASES.items()},
                  archives_sha256={VERSION: archive_hash}, runtime_sha256=script_hash,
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
