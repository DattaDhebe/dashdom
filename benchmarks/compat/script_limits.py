"""Compare local script-count boundaries and recovery after module evaluation.

Run with --dashdom PATH and optionally --chrome PATH, --edge PATH,
--brave PATH or --browser firefox. Use --baseline for the v2.0.2 contract.
The report distinguishes a successful read from an expected JavaScript
failure. Only fixed outcome codes, version numbers and hashes are retained.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recovery

DEFAULT = 64
RAISED = 96
HEADER = "<!doctype html><meta charset=utf-8><title>Script limits</title><main>Wait</main>"
PRIVATE = "private module detail"
OPTIONS = ["--javascript", "--compare-static", "--extract", "main", "--limit", "1",
           "--max-pages", "1", "--max-depth", "0", "--delay-ms", "0", "--concurrency", "1",
           "--max-subrequests", "0", "--idle-ms", "15", "--wait-for", "main#done"]


def ordered(count):
    # Every script contributes an observable value. Only the last one presents the result.
    pieces = ["globalThis.steps = [1]"]
    pieces.extend(f"globalThis.steps.push({i})" for i in range(2, count + 1))
    pieces[-1] += """; const main = document.querySelector("main");
        main.textContent = globalThis.steps.join(","); main.id = "done";"""
    markup = "".join(f"<script>{piece}</script>" for piece in pieces)
    return dict(html=HEADER + markup, script=None, count=count, exceptions=0,
                expected=",".join(str(i) for i in range(1, count + 1)))


CASES = {f"ordered_{count}": ordered(count) for count in (64, 80, 96, 97)}
CASES["module_after_await"] = dict(html=HEADER + f"""
    <script type="module">
        await Promise.resolve();
        document.querySelector("main").textContent = "After await";
        throw new TypeError("{PRIVATE}");
    </script>
    <script type="module">
        window.addEventListener("load", () => {{
            const main = document.querySelector("main");
            main.textContent += " independent";
            main.id = "done";
        }});
    </script>""", script=None, count=2, exceptions=1, expected="After await independent")


def compact(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def suite_digest():
    fixtures = [CASES, recovery.PAGE, recovery.ROBOTS, recovery.RESOURCES[recovery.ROBOTS],
                recovery.CSP, OPTIONS, DEFAULT, RAISED]
    return hashlib.sha256(compact(fixtures).encode("ascii")).hexdigest()


def profiles(baseline):
    return {"strict": dict(max_scripts=DEFAULT, recover_scripts=False),
            "recover": dict(max_scripts=DEFAULT if baseline else RAISED, recover_scripts=True)}


def expected(test, profile, baseline):
    if test["count"] > profile["max_scripts"]:
        return "javascript"
    if test["exceptions"] and (baseline or not profile["recover_scripts"]):
        return "javascript"
    return "read"


def native(binary, origin, test, profile):
    command = [binary, "--allow-private-network", "--allow-origin", origin,
               "crawl", origin + recovery.PAGE, *OPTIONS]
    if profile["max_scripts"] != DEFAULT:
        command.extend(["--max-scripts", str(profile["max_scripts"])])
    if profile["recover_scripts"]:
        command.append("--recover-scripts")
    raw = subprocess.check_output(command, timeout=15, stderr=subprocess.PIPE)
    report = json.loads(raw)
    if PRIVATE in compact(report):
        return "redaction"
    page, = report["pages"]
    if page["url"] != origin + recovery.PAGE or page["status"] != 200:
        return "navigation"
    stats = dict(subrequests=0, blocked_by_robots=0, over_budget=0)
    if profile["max_scripts"] != DEFAULT:
        stats["max_scripts"] = profile["max_scripts"]
    if compact(report.get("javascript")) != compact(stats):
        return "requests"
    control = page["control"]
    # The planner stops counting once the first excess script establishes failure.
    count = min(test["count"], profile["max_scripts"] + 1)
    if control["texts"] != ["Wait"] or type(control["script_candidates"]) is not int or control["script_candidates"] != count:
        return "control"
    failed = "error" in page
    if profile["recover_scripts"]:
        issues = dict(blocked_sources=0, failed_sources=0, exceptions=0 if failed else test["exceptions"])
        if compact(page.get("script_issues")) != compact(issues):
            return "diagnostics"
    elif "script_issues" in page:
        return "diagnostics"
    if failed:
        if page["error"] == "javascript" and control["initialized"] is False and "texts" not in page:
            return "javascript"
        return "unexpected_failure"
    return "read" if control["initialized"] is True and page.get("texts") == [test["expected"]] else "output"


def attempt(reader, engine, test, option):
    try:
        with recovery.fixture(test) as (origin, trace):
            status = reader(engine, origin, test, option)
    except Exception:
        return "adapter"
    paths = [recovery.ROBOTS, recovery.PAGE] if reader is native else [recovery.PAGE]
    return status if trace == paths else "requests"


def evaluate(binary, version, baseline):
    modes = profiles(baseline)
    targets = {name: {mode: expected(test, profile, baseline) for mode, profile in modes.items()}
               for name, test in CASES.items()}
    observed = {name: {mode: attempt(native, binary, test, profile) for mode, profile in modes.items()}
                for name, test in CASES.items()}
    reads = {mode: sum(row[mode] == "read" for row in observed.values()) for mode in modes}
    return dict(version=version, profiles=modes, expected=targets, cases=observed,
                successful_reads=reads, passed=observed == targets)


def reference(browser):
    cases = {name: {mode: attempt(recovery.reference, browser, test, enabled)
                    for mode, enabled in (("static", False), ("scripted", True))}
             for name, test in CASES.items()}
    version = browser.version if re.fullmatch(r"\d+(?:\.\d+){1,4}", browser.version) else None
    passed = all(value == "pass" for row in cases.values() for value in row.values())
    return dict(version=version, cases=cases, passed=passed and version is not None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", required=True, type=Path)
    parser.add_argument("--baseline", action="store_true", help="Expect v2.0.2 without --max-scripts")
    parser.add_argument("--browser", choices=recovery.ENGINES, action="append", default=[])
    for name in recovery.ENGINES:
        parser.add_argument("--" + name, type=Path, help=f"Also run the selected {name} executable")
    parser.add_argument("--output", type=Path, help="Write a new JSON file instead of stdout")
    args = parser.parse_args(argv)
    browsers = list(dict.fromkeys(args.browser + [n for n in recovery.ENGINES if getattr(args, n)]))
    if "brave" in browsers and not args.brave:
        parser.error("--browser brave requires --brave PATH")
    try:
        binary = args.dashdom.resolve(strict=True)
        with binary.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        version = subprocess.check_output([binary, "--version"], stderr=subprocess.PIPE, timeout=15).decode().strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        parser.error("Unable to identify the DashDOM executable")
    if not re.fullmatch(r"dashdom \d+\.\d+\.\d+", version) or (args.baseline and version != "dashdom 2.0.2"):
        parser.error("Expected a stable DashDOM version, specifically 2.0.2 for --baseline")
    results = {"dashdom": evaluate(binary, version, args.baseline)}
    if browsers:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for name in browsers:
                try:
                    with recovery.launch(pw, name, getattr(args, name)) as browser:
                        results[name] = reference(browser)
                except Exception:
                    results[name] = dict(passed=False, error="launch")
    passed = all(engine["passed"] for engine in results.values())
    report = dict(format="dashdom-local-script-limits-v1", public_corpus_credit=0,
                  baseline=args.baseline, fixture_sha256=suite_digest(), dashdom_sha256=digest,
                  engines=results, verified_by_all=passed if browsers else None)
    if args.output:
        with args.output.open("x", encoding="utf-8") as output:
            print(compact(report), file=output)
    else:
        print(compact(report))
    return int(not passed)


if __name__ == "__main__":
    sys.exit(main())
