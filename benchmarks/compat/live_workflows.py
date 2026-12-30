"""Run the fixed public read tasks with JavaScript in separate confined processes."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run import normalize, reviewed_plan, sites

ROOT = HERE.parents[1]
SANDBOX = ROOT / "integrations/isolation/linux_sandbox.py"
OPTIONS = [
    "--max-pages", "3", "--max-depth", "0", "--concurrency", "1",
    "--delay-ms", "2000", "--javascript", "--max-subrequests", "8",
    "--idle-ms", "300", "--compare-static", "--limit", "100",
]
TIMEOUT = 80
PLAN_SHA256 = "3a54392143d9735f2a1345f2c3de7cf39b1139f3457920bbc0f67799eb588659"
ERRORS = {
    "javascript", "timeout", "http_status", "not_html", "response_too_large",
    "document", "page_changed", "request_failed", "cross_origin_redirect",
}


def plan():
    rows = sites()
    # The new run uses the reviewed selectors, but tries all original sites.
    _, updates = reviewed_plan(rows)
    return [{**row, **updates.get(row["id"], {})} for row in rows]


def digest(rows):
    definition = {"tasks": rows, "flags": OPTIONS, "timeout_seconds": TIMEOUT,
                  "criterion": "casefolded substring in one settled text, v1"}
    return hashlib.sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest()


def command(binary, args):
    # Neither the page nor the confined worker needs CI variables or credentials.
    return subprocess.run(
        [sys.executable, "-I", "-B", str(SANDBOX), str(os.getpid()), str(binary),
         "--https-only", *args], capture_output=True, timeout=TIMEOUT,
        env={"TOKIO_WORKER_THREADS": "2", "LANG": "C.UTF-8"},
    )


def count(value, limit=65535):
    if type(value) is not int or not 0 <= value <= limit:
        raise ValueError("Unexpected count")
    return value


def matched(texts, row):
    if not isinstance(texts, list) or len(texts) > 100:
        raise ValueError("Invalid text list")
    expected = normalize(row["contains"])
    return any(expected in normalize(item) for item in texts)


def classify(row, report):
    """Copy only bounded counters and known categories from the worker."""
    pages = report["pages"]
    # A denied seed returns before a tab or script counters exist. Only
    # this exact early exit can legitimately omit the JavaScript report.
    if pages == [] and "javascript" not in report and count(report["blocked"]) == 1:
        return {"robots": count(report["robots_status"], 599), "subrequests": 0,
                "denied": 0, "over_budget": 0, "result": "robots_denied"}
    stats = report["javascript"]
    out = {"robots": count(report["robots_status"], 599),
           "subrequests": count(stats["subrequests"], 8),
           "denied": count(stats["blocked_by_robots"]),
           "over_budget": count(stats["over_budget"])}
    if not pages:
        return {**out, "result": "robots_denied" if report["blocked"] else "no_page"}
    page = pages[-1]
    if "script_issues" in page:
        for key in ("blocked_sources", "failed_sources", "exceptions"):
            out[key] = count(page["script_issues"][key], 64)
    if page.get("status") is not None:
        out["http"] = count(page["status"], 599)
    if 300 <= out.get("http", 0) < 400 and not page.get("error"):
        return {**out, "result": "robots_denied" if report["blocked"] else "redirect"}
    control = page.get("control")
    if control is not None:
        out.update(static_match=matched(control["texts"], row),
                   candidates=count(control["script_candidates"], 1_000_000),
                   initialized=control["initialized"] is True)
    error = page.get("error")
    if error:
        return {**out, "result": error if error in ERRORS else "other_error"}
    if not out.get("initialized") or not 200 <= out.get("http", 0) < 300:
        raise ValueError("Missing settled page control")
    texts = page["texts"]
    if matched(texts, row):
        partial = any(out.get(k) for k in ("blocked_sources", "failed_sources", "exceptions"))
        result = "partial_match" if partial else "matched"
    elif out["static_match"]:
        result = "lost_match"
    else:
        result = "text_mismatch" if texts else "selector_missing"
    return {**out, "result": result, "matches": len(texts)}


def run_one(binary, row, recover=False):
    identity = {"id": row["id"], "group": row["group"], "language": row["language"]}
    try:
        proc = command(binary, ["--json-errors", "crawl", row["url"],
                                "--language", row["language"], "--extract", row["selector"],
                                *OPTIONS, *(["--recover-scripts"] if recover else [])])
        if proc.returncode:
            # Robots lookup and policy errors precede the report. Never relay stderr.
            diagnostic = json.loads(proc.stderr)["diagnostic"]
            stage = diagnostic["stage"]
            result = "access_" + stage if stage in {
                "network", "navigation", "policy", "request", "crawl", "input", "http"
            } else "access_error"
            return {**identity, "result": result}
        record = classify(row, json.loads(proc.stdout))
        if "static_match" in record and recover != ("exceptions" in record):
            raise ValueError("Unexpected script mode")
        return {**identity, **record}
    except subprocess.TimeoutExpired:
        return {**identity, "result": "worker_timeout"}
    except (ValueError, KeyError, IndexError, AttributeError, TypeError):
        return {**identity, "result": "invalid_report"}


def summarize(cases):
    outcomes = Counter(row["result"] for row in cases)
    successful = [row for row in cases if row["result"] == "matched"]
    summary = {
        "planned": len(cases),
        "matched": len(successful),
        "already_in_html": sum(row["static_match"] for row in successful),
        "appeared_after_scripts": sum(not row["static_match"] for row in successful),
        "static_matches": sum(row.get("static_match", False) for row in cases),
        "pages_with_control": sum("static_match" in row for row in cases),
        "with_script_candidates": sum(row.get("candidates", 0) > 0 for row in cases),
        "outcomes": dict(sorted(outcomes.items())),
    }
    if any("exceptions" in row for row in cases):
        partial = [row for row in cases if row["result"] == "partial_match"]
        summary["partial_matches"] = len(partial)
        summary["partial_already_in_html"] = sum(row["static_match"] for row in partial)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="contact all 100 public sites")
    parser.add_argument("--dashdom", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--recover-scripts", action="store_true",
                        help="record partial reads separately after recoverable script failures")
    args = parser.parse_args()
    rows = plan()
    if digest(rows) != PLAN_SHA256:
        parser.error("The public test plan changed. Review and version it before running.")
    if not args.live:
        print(f"Offline plan verified ({len(rows)} sites, {PLAN_SHA256})")
        return
    if not args.dashdom or not args.output or args.output.exists():
        parser.error("--live requires --dashdom and a new --output path")
    if sys.platform != "linux" or os.geteuid() == 0:
        parser.error("Live testing requires a non-root Linux worker with native isolation")
    binary = args.dashdom.resolve(strict=True)
    version = command(binary, ["--version"])
    if version.returncode or not re.fullmatch(rb"dashdom \d+\.\d+\.\d+\s*", version.stdout):
        parser.error("Confined binary preflight failed. No public requests issued.")
    with binary.open("rb") as handle:
        binary_sha256 = hashlib.file_digest(handle, "sha256").hexdigest()
    evidence = {
        "schema": 1, "mode": "public_js_read", "plan_sha256": PLAN_SHA256,
        "script_policy": "recover" if args.recover_scripts else "strict",
        "version": version.stdout.decode().strip(),
        "binary_sha256": binary_sha256,
        "started": datetime.now(timezone.utc).isoformat(),
    }
    for key, pattern in [("GITHUB_SHA", r"[0-9a-f]{40}"), ("GITHUB_RUN_ID", r"[0-9]+")]:
        value = os.environ.get(key, "")
        if re.fullmatch(pattern, value):
            evidence[key.lower()] = value
    with ThreadPoolExecutor(max_workers=4) as pool:
        cases = []
        for case in pool.map(lambda row: run_one(binary, row, args.recover_scripts), rows):
            cases.append(case)
            print("SITE " + json.dumps(case, separators=(",", ":")), flush=True)
    evidence.update(finished=datetime.now(timezone.utc).isoformat(), summary=summarize(cases))
    print("RUN " + json.dumps(evidence, separators=(",", ":")))
    evidence["cases"] = cases
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        json.dump(evidence, output, indent=2, ensure_ascii=True)
        output.write("\n")
    if evidence["summary"]["pages_with_control"] == 0 or any(
            case["result"] == "invalid_report" for case in cases):
        raise SystemExit("Invalid or missing worker measurements. Inspect the run before use.")


if __name__ == "__main__":
    main()
