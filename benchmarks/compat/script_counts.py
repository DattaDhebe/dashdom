"""Compare two script budgets on three fixed public reads. Offline unless --live."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_roster as collector
import roster as r
from roster import live, require

MODE = "public_script_counts"
LIMITS = (64, 256)
REVISIT = 60
SOURCE = live.ROOT / "docs/results/web-reads/988061b.json"
SOURCE_SHA256 = "f328f2b052356794b39f696018590d2a17e7aa03a70b8779847b910643e02601"
PLAN_SHA256 = "3a162d9cf6ab44339740d35c880611595f6515196d1e45be0d5429770814b3e5"


def arguments(row, limit):
    # Omit the option in the control arm to exercise the real default.
    return ["--allow-origin", "https://" + row["id"], "--json-errors", "crawl", row["url"],
            "--language", row["language"], "--extract", row["selector"], *live.OPTIONS,
            "--recover-scripts", "--retries", "0",
            *([] if limit == 64 else ["--max-scripts", str(limit)])]


def digest(rows):
    return r.digest(dict(mode=MODE, parent_plan_sha256=r.LEGACY, selection_sha256=SOURCE_SHA256,
                         revisit_seconds=REVISIT, timeout_seconds=live.TIMEOUT,
                         tasks=rows, limits=LIMITS, attempts=1,
                         commands=[["--https-only", *arguments(row, limit)]
                                   for limit in LIMITS for row in rows]))


def plan():
    source = r.read(SOURCE)
    require(r.digest(source) == SOURCE_SHA256, "Selection study changed")
    rows = [row for row, case in zip(r.legacy(), source["cases"], strict=True)
            if case.get("candidates") == 65 and case["result"] == "javascript"
            and case["initialized"] is False and case["subrequests"] == 0]
    require(len(rows) == 3 and digest(rows) == PLAN_SHA256, "Script count plan changed")
    return rows


def classify(row, limit, report):
    """Validate the worker's limits and keep only the public read classifications."""
    pages = report["pages"]
    require(isinstance(pages, list) and len(pages) <= 3 and not report.get("retry_failures")
            and r.number(report["robots_status"], 599) in (200, 204, 404, 410)
            and r.number(report["delay_ms"], 60000) >= 2000, "Unexpected crawl policy")
    r.number(report["blocked"], 65535)
    for index, page in enumerate(pages):
        dest = urlsplit(page["url"])
        require(dest.scheme == "https" and dest.netloc == row["id"] and page["depth"] == 0
                and "attempt" not in page and (index or page["url"] == row["url"])
                and (index == len(pages) - 1 or page["status"] in (301, 302, 303, 307, 308)),
                "Unexpected host, seed, redirect or repeated request")
    # A denied seed returns before the script runtime is set up.
    if pages or "javascript" in report:
        stats = report["javascript"]
        require(("max_scripts" in stats) == (limit != 64)
                and r.number(stats.get("max_scripts", 64), 256) == limit, "Wrong script limit")
    result = live.classify(row, report)
    if "static_match" in result:
        require("exceptions" in result and type(pages[-1]["control"]["initialized"]) is bool,
                "Missing recovery counters or invalid control")
        result["candidate_lower_bound"] = r.number(result["candidates"], limit + 1) > limit
        if result["candidate_lower_bound"]:
            require(not result["initialized"] and result["result"] == "javascript"
                    and result["subrequests"] == 0, "Inconsistent script limit failure")
    return result


def attempt(binary, row, limit):
    try:
        proc = live.command(binary, arguments(row, limit))
        if proc.returncode:
            stage = json.loads(proc.stderr, object_pairs_hook=r.unique)["diagnostic"]["stage"]
            allowed = {"network", "navigation", "policy", "request", "crawl", "input", "http"}
            return {"result": "access_" + stage if stage in allowed else "access_error"}
        return classify(row, limit, json.loads(proc.stdout, object_pairs_hook=r.unique))
    except subprocess.TimeoutExpired:
        return {"result": "worker_timeout"}
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        return {"result": "invalid_report"}


def now():
    return datetime.now(timezone.utc).isoformat()


def collect(rows, report, measure, save):
    previous = {}
    for limit in LIMITS:
        for row in rows:
            host = row["id"]
            if host in previous:
                time.sleep(max(0, REVISIT - (time.monotonic() - previous[host])))
            # Reserve each attempt before launching. Interrupted reads cannot be retried.
            case = dict(id=host, max_scripts=limit, started=now(), result="interrupted")
            report["cases"].append(case)
            save(report)
            observation = measure(row, limit)
            previous[host] = time.monotonic()
            case.update(observation, finished=now())
            save(report)
            print("SITE " + json.dumps(case), flush=True)
            require(case["result"] != "invalid_report", "Invalid worker report")
    summary = {str(limit): live.summarize([c for c in report["cases"] if c["max_scripts"] == limit])
               for limit in LIMITS}
    report.update(summary=summary, finished=now(),
                  valid=all(s["pages_with_control"] > 0 for s in summary.values()))
    save(report)
    print("RUN " + json.dumps(report, separators=(",", ":")), flush=True)
    require(report["valid"], "Missing worker measurements")


def run_live(rows, path, output):
    require(sys.platform == "linux" and os.geteuid() != 0, "Requires non-root Linux")
    binary = path.resolve(strict=True)
    identity = collector.identity(binary)
    with binary.open("rb") as handle:
        checksum = hashlib.file_digest(handle, "sha256").hexdigest()
    version = live.command(binary, ["--version"])
    require(not version.returncode and re.fullmatch(rb"dashdom \d+\.\d+\.\d+\s*", version.stdout),
            "Confined preflight failed")
    help_text = live.command(binary, ["crawl", "--help"])
    require(not help_text.returncode and b"--max-scripts" in help_text.stdout,
            "Missing script budget option")
    report = dict(schema=1, mode=MODE, plan_sha256=PLAN_SHA256, parent_plan_sha256=r.LEGACY,
                  selection_sha256=SOURCE_SHA256, public_corpus_credit=0, script_policy="recover",
                  limits=list(LIMITS), revisit_seconds=REVISIT, attempt=1, valid=False,
                  binary_sha256=checksum, version=version.stdout.decode().strip(), started=now(), cases=[])
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for key, pattern in [("GITHUB_SHA", r"[0-9a-f]{40}"), ("GITHUB_RUN_ID", r"[0-9]+"),
                             ("GITHUB_RUN_ATTEMPT", "1")]:
            require(re.fullmatch(pattern, os.environ.get(key, "")), "Invalid CI identity or rerun")
            report[key.lower()] = os.environ[key]

    def measure(row, limit):
        require(collector.identity(binary) == identity, "Executable changed")
        result = attempt(binary, row, limit)
        require(collector.identity(binary) == identity, "Executable changed")
        return result

    # Exclusive creation precedes all public reads. Subsequent checkpoints are atomic.
    with output.open("xb"):
        pass
    collect(rows, report, measure, lambda data: collector.persist(output, data))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--dashdom", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    rows = plan()
    if not args.live:
        print("Offline script count plan verified", PLAN_SHA256)
        return
    if not args.dashdom or not args.output or args.output.exists():
        parser.error("--live requires --dashdom and a fresh --output path")
    try:
        run_live(rows, args.dashdom, args.output)
    except (OSError, subprocess.SubprocessError, ValueError):
        parser.error("Check non-root Linux isolation, binary, CI identity, output and measurements")


if __name__ == "__main__":
    main()
