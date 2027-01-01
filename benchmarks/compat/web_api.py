"""Compare selected browser APIs on script-off and script-on local documents."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from interactions import REFERENCES, summarize
from run import engines, measure, replay
from web_api_cases import cases
from component_cases import cases as components
from definition_cases import cases as definitions
from declarative_shadow_cases import cases as declarative
from slot_cases import cases as slots
from data_cases import cases as data_cases
from history_cases import cases as history_cases
from indexed_cases import cases as indexed_cases
from locale_cases import cases as locale_cases

SUITES = {"web-api": cases, "components": components, "data": data_cases,
          "history": history_cases, "indexed": indexed_cases, "locale": locale_cases,
          "definition": definitions, "declarative": declarative, "slots": slots}


def attempt(server, adapter, task, html):
    if adapter is None:
        return "launch_failed"
    path = f"/{task['id']}.html"
    url = f"http://127.0.0.1:{server.server_port}{path}"
    # The entire observation must be absent without JS. Neither a second
    # request nor a second matching element is valid in either phase.
    for enabled in (False, True):
        server.page = (path, "text/html; charset=utf-8", html, enabled)
        with server.count_lock:
            start = server.requests
        status = measure(adapter, url, dict(task, javascript=enabled))["result"]
        if status not in {"pass", "content_mismatch", "no_match"}:
            return status if enabled else "control_failed"
        with server.count_lock:
            if server.requests - start != 1:
                return "request_count"
        if not enabled and status != "no_match":
            return "already_present"
        if enabled:
            return status


def suite_hash(fixtures):
    inputs = [dict(task, sha256=hashlib.sha256(html).hexdigest()) for task, html in fixtures]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def compare(before, after, suite="web-api"):
    """Check both saved reports against the current fixture set, without launching browsers."""
    fixtures = list(SUITES[suite]())
    ids = [task["id"] for task, _ in fixtures]
    digest = suite_hash(fixtures)
    for report in (before, after):
        if (report["format"] != f"dashdom-local-{suite}-v1" or report["suite_sha256"] != digest
                or report["public_corpus_credit"] != 0 or not re.fullmatch("[0-9a-f]{64}", report["dashdom_sha256"])
                or [row["id"] for row in report["cases"]] != ids):
            raise ValueError("Report must identify the same ordered local fixture set")
        versions = report["versions"]
        if set(versions) != {"dashdom", *REFERENCES} or not all(versions.values()):
            raise ValueError("All four engines must be present")
        if summarize(report["cases"], versions) != report["summary"]:
            raise ValueError("Report summary disagrees with case outcomes")
        if any(row["engines"][name] != "pass" for name in REFERENCES for row in report["cases"]):
            raise ValueError("A reference failed to confirm the expected answer")
    if before["dashdom_sha256"] == after["dashdom_sha256"]:
        raise ValueError("Expected distinct DashDOM executables")
    if any(before["versions"][name] != after["versions"][name] for name in REFERENCES):
        raise ValueError("Reference browser versions changed")

    def passed(report):
        return {row["id"] for row in report["cases"] if row["engines"]["dashdom"] == "pass"}

    old, new = passed(before), passed(after)
    return dict(selected=len(ids), before=len(old), after=len(new), gained=sorted(new - old),
                lost=sorted(old - new), outstanding=sorted(set(ids) - new), public_corpus_credit=0)


def run(args, suite="web-api"):
    fixtures = list(SUITES[suite]())
    digest = suite_hash(fixtures)
    with args.dashdom.open("rb") as binary:
        executable = hashlib.file_digest(binary, "sha256").hexdigest()
    started = datetime.now(timezone.utc).isoformat()
    rows = []
    with ExitStack() as stack:
        adapters = engines(args, stack)
        versions = {name: obj.version if obj else None for name, obj in adapters.items()}
        server = stack.enter_context(replay())
        for task, html in fixtures:
            results = {name: attempt(server, adapter, task, html) for name, adapter in adapters.items()}
            rows.append(dict(id=task["id"], engines=results))
    return dict(format=f"dashdom-local-{suite}-v1", started_utc=started, suite_sha256=digest,
                dashdom_sha256=executable, versions=versions, public_corpus_credit=0,
                summary=summarize(rows, versions), cases=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dashdom", type=Path)
    mode.add_argument("--compare", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--suite", choices=SUITES, default="web-api")
    parser.add_argument("--browser", action="append", choices=REFERENCES)
    parser.add_argument("--chrome", type=Path, help="Optional local Chrome for Testing executable")
    args = parser.parse_args()
    if args.compare:
        if args.browser or args.chrome:
            parser.error("Offline comparison does not take browser options")
        try:
            delta = compare(*(json.loads(path.read_bytes()) for path in args.compare), suite=args.suite)
        except (KeyError, TypeError, ValueError, OSError) as error:
            parser.error(str(error))
        print(json.dumps(delta, indent=2))
        return int(bool(delta["outstanding"]))
    report = run(args, args.suite)
    print(json.dumps(report, indent=2))
    return int(not report["summary"]["all_passed"])


if __name__ == "__main__":
    sys.exit(main())
