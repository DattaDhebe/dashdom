"""Check independent jQuery ready callbacks with and without crawl recovery.

Use the same pinned npm archives as check_jquery.py. Each run serves a new
loopback fixture. A strict JavaScript failure is expected only for the
throwing case. Save the redacted report even when the build fails a check.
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
import check_jquery as jq
from compat import recovery


SCRIPT = "/jquery.min.js"
IDLE_MS = 300
PRIVATE = "private callback detail"
ANSWER = "Route 24"
CASES = {
    key: recovery.case(f"""<script src="{SCRIPT}"></script>
<script>
jQuery(function () {{ {first} }});
jQuery(function () {{ jQuery("main").text("Route " + 24).attr("id", "done"); }});
</script>""", ANSWER, script=SCRIPT, strict_failure=bool(first), exceptions=int(bool(first)))
    for key, first in (("healthy", ""), ("throwing", f'throw new TypeError("{PRIVATE}");'))
}


def native(binary, origin, test, mode, row):
    recover = mode == "recover"
    url = origin + recovery.PAGE
    command = [binary, "--allow-private-network", "--allow-origin", origin, "crawl", url,
               "--javascript", "--compare-static", "--extract", "main", "--limit", "1",
               "--max-pages", "1", "--max-depth", "0", "--delay-ms", "0", "--concurrency", "1",
               "--max-subrequests", "1", "--idle-ms", str(IDLE_MS), "--wait-for", "main#done"]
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
    if report["javascript"] != dict(subrequests=1, blocked_by_robots=0, over_budget=0):
        return "request_budget"
    control = page["control"]
    row["control"] = control["texts"] == ["Wait"] and control["script_candidates"] == 2
    if not row["control"]:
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
    if control["initialized"] is not True or page.get("texts") != [ANSWER]:
        return "output"
    if recover and page.get("script_issues") != test["issues"]:
        return "diagnostics"
    return "exact"


def reference(browser, origin, test, mode, row):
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
        page.on("pageerror", lambda error: errors.append(error.name == "TypeError" and error.message == PRIVATE))
        page.set_default_timeout(5000)
        response = page.goto(origin + recovery.PAGE)
        if scripted:
            page.locator("main#done").wait_for(state="attached")
            # jQuery reports an error on a later timer after the other handler runs.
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
    if mode != "static":
        requests.append(SCRIPT)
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


def evaluate(reader, engine, scripts):
    result = {}
    modes = ("strict", "recover") if reader is native else ("static", "scripted")
    for version, source in scripts.items():
        # The shared server only serves the requested fixture's one script.
        recovery.RESOURCES[SCRIPT] = (200, "text/javascript", source)
        try:
            result[version] = {name: {mode: attempt(reader, engine, test, mode) for mode in modes}
                               for name, test in CASES.items()}
        finally:
            del recovery.RESOURCES[SCRIPT]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("archives", type=Path)
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--output", type=Path, help="Write JSON to a new file instead of stdout")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("choose a new report path")
    scripts = {v: jq.resources(args.archives, v)[jq.SCRIPT].decode("utf-8") for v in jq.ARCHIVES}
    binary = args.binary.resolve(strict=True)
    hashes = {"dashdom": jq.digest(binary)}
    version = subprocess.check_output([binary, "--version"], timeout=15, stderr=subprocess.PIPE).decode().strip()
    if not re.fullmatch(r"dashdom \d+\.\d+\.\d+", version):
        parser.error("unsupported version format")
    versions = {"dashdom": version}
    checks = {"dashdom": evaluate(native, binary, scripts)}
    if jq.digest(binary) != hashes["dashdom"]:
        parser.error("DashDOM binary changed")
    if args.chrome:
        from playwright.sync_api import sync_playwright
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = jq.digest(chrome)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=chrome, chromium_sandbox=True, timeout=15000,
                                    args=["--disable-background-networking", "--no-proxy-server",
                                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]) as browser:
                versions["chrome"] = browser.version
                checks["chrome"] = evaluate(reference, browser, scripts)
        if jq.digest(chrome) != hashes["chrome"]:
            parser.error("Chrome binary changed")
    passed = all(row["passed"] for runs in checks.values() for cases in runs.values()
                 for modes in cases.values() for row in modes.values())
    report = dict(mode="jquery_ready_loopback", public_corpus_credit=0, idle_ms=IDLE_MS,
                  page_sha256={name: sha256(case["html"].encode()).hexdigest() for name, case in CASES.items()},
                  archives_sha256=jq.ARCHIVES, binary_sha256=hashes, versions=versions, checks=checks, passed=passed)
    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(output)
    else:
        sys.stdout.write(output)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
