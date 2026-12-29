"""Compare script-off and script-on reads of reviewed, local HTML. Never collect sites."""
import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect import HTML_LIMIT, MANIFEST, sites
from run import engines, measure, replay

ROOT = Path(__file__).resolve().parents[2]
FORMAT = "dashdom-js-snapshots-v1"
PROJECT = (
    ("booking.html?lang=es", "es", "body #confirm", "Confirmar asiento"),
    ("reading.html?lang=es", "es", "body h1", "Llega al ferry de la mañana"),
    ("challenges.html", "en", "body #heading", "Find the first two open routes"),
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique_keys(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate plan key")
    return result


def load_plan(path, candidates):
    with path.open("rb") as source:
        raw = source.read(HTML_LIMIT + 1)
    if len(raw) > HTML_LIMIT:
        raise ValueError("Plan is too large")
    plan = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    if (not isinstance(plan, dict) or set(plan) != {"format", "tasks"} or plan["format"] != FORMAT
            or not isinstance(plan["tasks"], list) or not 1 <= len(plan["tasks"]) <= len(candidates)):
        raise ValueError("Expected a versioned plan with at least one task")
    tasks = {}
    eligible = {site["id"] for site in candidates}
    for task in plan["tasks"]:
        if (not isinstance(task, dict) or set(task) != {"id", "sha256", "target_id", "expected"}
                or not all(isinstance(value, str) for value in task.values())
                or task["id"] not in eligible or task["id"] in tasks
                or not re.fullmatch("[a-f0-9]{64}", task["sha256"])
                or not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,127}", task["target_id"])
                or not 1 <= len(task["expected"]) <= 1000
                or task["expected"] != " ".join(task["expected"].split())):
            raise ValueError("Invalid task or repeated host")
        tasks[task["id"]] = task
    return digest(raw), tasks


def load_html(directory, name, expected):
    path = directory / name
    try:
        if path.is_symlink() or not path.is_file() or path.resolve().parent != directory.resolve():
            return None, "missing_or_invalid_file"
        with path.open("rb") as source:
            data = source.read(HTML_LIMIT + 1)
        if not data or len(data) > HTML_LIMIT:
            return None, "invalid_size"
        if expected and digest(data) != expected:
            return None, "digest_mismatch"
        data.decode("utf-8")
        return data, None
    except (OSError, UnicodeError):
        return None, "unreadable_html"


def sources(plan, candidates, tasks):
    if plan is None:
        for path, lang, selector, expected in PROJECT:
            name = path.partition("?")[0]
            html, reason = load_html(ROOT / "docs", name, None)
            yield name, "/" + path, lang, selector, expected, html, reason
        return
    for site in candidates:
        host = site["id"]
        if host not in tasks:
            yield host, None, None, None, None, None, "not_planned"
            continue
        task = tasks[host]
        html, reason = load_html(plan.parent, host + ".html", task["sha256"])
        path = quote(urlsplit(site["url"]).path, safe="/%")
        selector = "body #" + task["target_id"] + ":not(title)"
        yield host, path, site["language"], selector, task["expected"], html, reason


def classify(control, enabled):
    if control == "pass":
        return "already_static"
    if control not in ("no_match", "content_mismatch"):
        return "control_failed"
    return "js_verified" if enabled == "pass" else "js_failed"


def summarize(rows, names):
    tested = [row for row in rows if "engines" in row]
    counts = {name: dict(Counter(row["engines"][name]["result"] for row in tested)) for name in names}
    # DashDOM-only diagnostics can never stand in for independent agreement.
    paired = sum(all(outcome["result"] == "js_verified" for outcome in row["engines"].values())
                 for row in tested) if len(names) > 1 else None
    return dict(selected=len(rows), available=len(tested),
                unavailable=dict(Counter(row["unavailable"] for row in rows if "unavailable" in row)),
                results=counts, verified_by_all=paired)


def run(args):
    candidates = sites()
    plan = args.trusted_plan
    fingerprint, tasks = load_plan(plan, candidates) if plan else (None, {})
    report = dict(format=FORMAT, mode="trusted_snapshots" if plan else "project_demo",
                  started_utc=datetime.now(timezone.utc).isoformat(),
                  plan_sha256=fingerprint, manifest_sha256=digest(MANIFEST.read_bytes()) if plan else None,
                  dashdom_sha256=digest(args.dashdom.read_bytes()),
                  public_corpus_credit=0, broader_website_compatibility="not_measured", cases=[])
    with ExitStack() as stack:
        adapters = engines(args, stack)
        report["versions"] = {key: adapter.version if adapter else None for key, adapter in adapters.items()}
        server = stack.enter_context(replay())
        for name, path, lang, selector, expected, html, reason in sources(plan, candidates, tasks):
            if reason:
                report["cases"].append(dict(id=name, unavailable=reason))
                continue
            url = f"http://127.0.0.1:{server.server_port}{path}"
            checks = {key: {} for key in adapters}
            for javascript, phase in ((False, "control"), (True, "enabled")):
                server.page = (path, "text/html; charset=utf-8", html, javascript)
                case = dict(language=lang, selector=selector, contains=expected, exact=True, javascript=javascript)
                for key, adapter in adapters.items():
                    checks[key][phase] = measure(adapter, url, case)["result"]
            for check in checks.values():
                check["result"] = classify(check["control"], check["enabled"])
            report["cases"].append(dict(id=name, sha256=digest(html), engines=checks))
    report["summary"] = summarize(report["cases"], adapters)
    return report


def failed(report):
    summary = report["summary"]
    return (summary["available"] == 0 or any(key != "not_planned" for key in summary["unavailable"])
            or any(counts.get("js_verified", 0) != summary["available"] for counts in summary["results"].values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", choices=("chrome", "edge", "firefox"), action="append")
    parser.add_argument("--chrome", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--project", action="store_true", help="Exercise three local DashDOM pages")
    mode.add_argument("--trusted-plan", type=Path, help="Run authorized, reviewed self-contained pages only")
    report = run(parser.parse_args())
    print(json.dumps(report, indent=2))
    sys.exit(failed(report))
