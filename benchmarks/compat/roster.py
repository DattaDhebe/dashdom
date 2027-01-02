"""Offline registration and first-attempt evidence checks for the public workflow study."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_workflows as live

FORMAT = "dashdom-public-roster-v1"
RESULT = "dashdom-public-cohort-v1"
LEGACY = "3a54392143d9735f2a1345f2c3de7cf39b1139f3457920bbc0f67799eb588659"
COHORTS = ("legacy", "scripted", "interaction")
ENGINES = ("dashdom", "chrome", "edge", "firefox")
FAILED = {"denied", "unavailable", "timeout", "failed", "partial", "miss"}
BOUND = 2 * 1024 * 1024


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def fields(obj, names):
    require(isinstance(obj, dict) and set(obj) == set(names), "Unexpected or missing fields")


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate JSON field")
    return obj


def read(path):
    with path.open("rb") as f:
        raw = f.read(BOUND + 1)
    require(len(raw) <= BOUND, "Input exceeds 2 MiB")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def text_digest(text):
    """The observation of an absent control is JSON null. Empty text is a distinct value."""
    if text is None:
        return None
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


def pin(value, size=64):
    require(isinstance(value, str) and re.fullmatch(rf"[a-f0-9]{{{size}}}", value)
            and len(set(value)) >= 8 and value != value[:8] * (size // 8), "Invalid digest or revision")


def string(value, pattern=None):
    require(isinstance(value, str) and 0 < len(value.encode()) <= 1000
            and value == " ".join(value.split()) and not re.search(r"[\x00-\x1f\x7f<>]", value)
            and not re.search(r"(?i)\b(?:todo|tbd|placeholder|dummy|changeme|replace_me)\b|…|\.\.\.", value)
            and (pattern is None or re.fullmatch(pattern, value)), "Invalid or placeholder text")
    return value


def number(value, limit):
    require(type(value) is int and 0 <= value <= limit, "Invalid counter")
    return value


def request_budget(row):
    """Use the original ceilings only for the frozen substring tasks."""
    if "contains" in row:
        require(not {"after", "button", "documents", "subrequests"}.intersection(row), "Mixed task types")
        return 3, 8
    documents = number(row.get("documents"), 3)
    require(documents >= 1, "Missing document request")
    return documents, number(row.get("subrequests"), 8)


def legacy():
    rows = live.plan()
    require(live.PLAN_SHA256 == live.digest(rows) == LEGACY and len(rows) == 100,
            "The original public plan changed")
    return rows


def starter():
    legacy()
    return {
        "format": FORMAT, "legacy_sha256": LEGACY, "script_policy": "strict",
        "run_id": None, "revision": None,
        "engines": {name: {"version": None, "binary_sha256": None} for name in ENGINES},
        "scripted": [], "interaction": [],
    }


def identities(plan):
    string(plan["run_id"], r"[a-z0-9][a-z0-9_-]{7,63}")
    pin(plan["revision"], 40)
    engine_identities(plan["engines"])


def engine_identities(engines):
    fields(engines, ENGINES)
    hashes = set()
    for name, engine in engines.items():
        fields(engine, ["version", "binary_sha256"])
        pattern = r"[1-9]\d*\.\d+\.\d+" if name == "dashdom" else r"[1-9]\d*(?:\.\d+){1,3}"
        string(engine["version"], pattern)
        pin(engine["binary_sha256"])
        hashes.add(engine["binary_sha256"])
    require(len(hashes) == len(ENGINES), "Repeated engine binary")


def domain(value):
    domain_name = string(value, r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
    require(len(domain_name) <= 253 and not re.search(
        r"(^|\.)(?:example\.(?:com|net|org)|example|test|invalid|localhost|local|internal)$",
        domain_name), "Expected a public site")
    return domain_name


def target_field(row):
    require(isinstance(row, dict) and ("target_id" in row) != ("target_css" in row),
            "Choose exactly one ID or class target")
    return "target_css" if "target_css" in row else "target_id"


# Use only class compounds, optional type and position, and two combinators.
# Neither engine receives user-defined selector lists or arbitrary pseudo-classes.
CLASS_STEP = re.compile(
    r"([a-z][a-z0-9-]{0,31})?((?:\.[A-Za-z][A-Za-z0-9_-]{0,63}){1,3})"
    r"(:first-child|:nth-child\((?:[1-9][0-9]?|100)\))?"
)


def target_selector(row):
    """Validate the review target and scope both adapters to the document body."""
    field = target_field(row)
    if field == "target_id":
        target = "#" + string(row[field], r"[A-Za-z][A-Za-z0-9_-]{0,127}")
    else:
        target = row[field]
        require(isinstance(target, str) and 0 < len(target) <= 256, "Invalid CSS target length")
        steps = re.split(r" > | ", target)
        require(len(steps) <= 4, "Too many CSS steps")
        for step in steps:
            match = CLASS_STEP.fullmatch(string(step))
            require(match and match[1] not in {"html", "head", "body", "title", "script", "style",
                                               "noscript", "template"}, "Invalid CSS target")
            classes = match[2].split(".")[1:]
            require(len(classes) == len(set(classes)), "Repeated class")
    return f"body {target}:not(title)"


def definition_key(name, row):
    # Reordering classes or spelling first-child as nth-child(1) must not
    # admit a copy of an existing task. Keep the reviewed spelling in pins.
    selector = target_selector(row).replace(":nth-child(1)", ":first-child")
    selector = re.sub(r"(?:\.[A-Za-z][A-Za-z0-9_-]*){2,3}",
                      lambda m: "." + ".".join(sorted(m[0].split(".")[1:])), selector)
    return name, selector, row.get("button"), row.get("before"), row["after"]


def task(row, cohort):
    require(isinstance(row, dict) and "review_sha256" in row, "Missing task review")
    payload = row.copy()
    review = payload.pop("review_sha256")
    pin(review)
    return dict(candidate(payload, cohort), review_sha256=review)


def candidate(row, cohort):
    """Validate an unregistered task. A candidate cannot be used as a reviewed task."""
    require(cohort in COHORTS[1:], "Expected scripted or interaction task")
    names = {"site", "url", "language", "group", target_field(row), "after", "documents", "subrequests"}
    if cohort == "interaction":
        names.update({"button", "before"})
    fields(row, names)
    site = domain(row["site"])
    url = urlsplit(string(row["url"]))
    host = domain(url.netloc)
    require(url.scheme == "https" and row["url"].startswith("https://")
            and not any(ch in row["url"] for ch in " ?#\\")
            and url.path.startswith("/") and (host == site or host.endswith("." + site))
            and not site.startswith("www."), "Use a canonical HTTPS URL on the reviewed site")
    string(row["language"], r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
    string(row["group"], r"[a-z][a-z0-9-]{1,39}")
    target_selector(row)
    string(row["after"])
    request_budget(row)
    if cohort == "interaction":
        string(row["button"])
        if row["before"] is not None:
            require(string(row["before"]) != row["after"], "Expected a state change")
    return dict(row, id=host)


def register(plan):
    fields(plan, ["format", "legacy_sha256", "script_policy", "run_id", "revision", "engines",
                  "scripted", "interaction"])
    require(plan["format"] == FORMAT and plan["legacy_sha256"] == LEGACY
            and plan["script_policy"] == "strict", "Wrong roster version or policy")
    identities(plan)
    cohorts = {"legacy": legacy()}
    sites = {row["id"].removeprefix("www.") for row in cohorts["legacy"]}
    definitions, reviews = set(), set()
    for name in COHORTS[1:]:
        rows = plan[name]
        require(isinstance(rows, list) and len(rows) == 100, "Expected 100 tasks in each cohort")
        cohorts[name] = []
        for row in rows:
            item = task(row, name)
            site = row["site"]
            require(not any(site == other or site.endswith("." + other) or other.endswith("." + site)
                            for other in sites), "Repeated or overlapping site")
            definition = definition_key(name, row)
            require(definition not in definitions and row["review_sha256"] not in reviews,
                    "Duplicate task definition or review")
            sites.add(site)
            definitions.add(definition)
            reviews.add(row["review_sha256"])
            cohorts[name].append(item)
    pins = {k: plan[k] for k in ("run_id", "revision", "engines", "script_policy")}
    keys = {name: digest(rows) for name, rows in cohorts.items()}
    registration = digest(dict(pins, format=FORMAT, legacy_sha256=LEGACY, cohorts=keys))
    return dict(pins, registration=registration, cohorts=keys), cohorts


def outcome(name, row, record):
    require(isinstance(record, dict) and isinstance(record.get("result"), str),
            "Missing engine outcome")
    if record["result"] in FAILED:
        fields(record, ["result"])
        return record["result"]
    action = name == "interaction"
    required = {"result", "http", "documents", "subrequests", "clicks", "static_match",
                "initialized", "settled", "script_issues", "matches", "answer_sha256"}
    if action:
        required.update({"before_matches", "before_sha256"})
    fields(record, required)
    require(record["result"] == "observed" and all(type(record[k]) is bool
            for k in ("static_match", "initialized", "settled")), "Invalid observation")
    for key in ("http", "documents", "subrequests", "clicks", "script_issues", "matches"):
        number(record[key], 65535)
    pin(record["answer_sha256"])
    if action:
        number(record["before_matches"], 65535)
        if record["before_sha256"] is not None:
            pin(record["before_sha256"])
        if (record["before_matches"] != int(row["before"] is not None)
                or record["before_sha256"] != text_digest(row["before"])):
            return "initial_state"
    if (not 200 <= record["http"] < 300 or not record["initialized"] or not record["settled"]
            or record["script_issues"] or record["clicks"] != int(action)):
        return "state"
    if name == "legacy":
        # The legacy observation is the matching normalized fragment, never page contents.
        answer = live.normalize(row["contains"])
        if not 1 <= record["documents"] <= 3 or record["subrequests"] > 8:
            return "requests"
        if not 1 <= record["matches"] <= 100:
            return "matches"
    else:
        answer = row["after"]
        if any(record[k] != row[k] for k in ("documents", "subrequests")):
            return "requests"
        if record["static_match"] or record["matches"] != 1:
            return "control"
    return "pass" if record["answer_sha256"] == text_digest(answer) else "answer"


def cases_for(report, pins, cohorts):
    fields(report, ["registration", "run_id", "revision", "engines", "script_policy", "format", "cohort",
                    "cohort_sha256", "attempt", "cases"])
    name = report["cohort"]
    require(name in COHORTS and report["format"] == RESULT and number(report["attempt"], 1) == 1
            and report["cohort_sha256"] == pins["cohorts"][name]
            and all(report[k] == value for k, value in pins.items() if k != "cohorts"),
            "Mismatched cohort, attempt, run or build")
    rows = {row["id"]: row for row in cohorts[name]}
    cases = report["cases"]
    require(isinstance(cases, list) and len(cases) <= 100, "Unexpected cohort length")
    results = {}
    for case in cases:
        fields(case, ["id", "task_sha256", "observations"])
        key = case["id"]
        require(isinstance(key, str) and key in rows and key not in results
                and case["task_sha256"] == digest(rows[key]), "Unknown, duplicate or changed task")
        evidence = case["observations"]
        require(isinstance(evidence, dict) and set(evidence).issubset(ENGINES), "Unknown engine")
        results[key] = {k: outcome(name, rows[key], v) for k, v in evidence.items()}
    return name, results


def score(plan, registration, reports):
    pins, cohorts = register(plan)
    require(pins["registration"] == registration, "Registration changed")
    shards = {}
    for report in reports:
        name, results = cases_for(report, pins, cohorts)
        require(name not in shards, "Repeated cohort")
        shards[name] = results
    summary = Counter()
    groups = {}
    cases = []
    for name, rows in cohorts.items():
        counts = Counter()
        for row in rows:
            checks = shards.get(name, {}).get(row["id"], {})
            status = checks.get("dashdom", "missing")
            if status == "pass" and any(checks.get(ref) != "pass" for ref in ENGINES[1:]):
                status = "unverified"
            counts[status] += 1
            cases.append({"id": row["id"], "result": status, "engines": checks})
        groups[name] = dict(sha256=pins["cohorts"][name], planned=len(rows),
                            verified=counts["pass"], outcomes=dict(counts))
        summary.update(counts)
    complete = all(len(case["engines"]) == len(ENGINES) for case in cases)
    verified = summary["pass"]
    return dict(pins, planned=len(cases), verified=verified,
                complete=complete, gate_90=complete and verified >= 270,
                outcomes=dict(summary), cohorts=groups, cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="mode", required=True)
    cmds.add_parser("starter")
    cmds.add_parser("register").add_argument("plan", type=Path)
    check = cmds.add_parser("score")
    check.add_argument("plan", type=Path)
    check.add_argument("registration")
    check.add_argument("reports", type=Path, nargs="+")
    check.add_argument("--require-90", action="store_true")
    args = parser.parse_args()
    try:
        if args.mode == "starter":
            output = starter()
        elif args.mode == "register":
            output, cohorts = register(read(args.plan))
            output["tasks"] = {k: {r["id"]: digest(r) for r in rows} for k, rows in cohorts.items()}
            output["distribution"] = {
                name: {key: dict(Counter(row[key] for row in rows)) for key in ("group", "language")}
                for name, rows in cohorts.items()
            }
        else:
            require(len(args.reports) <= 3, "Too many cohort reports")
            output = score(read(args.plan), args.registration, (read(p) for p in args.reports))
    except (ValueError, OSError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(output, indent=2, sort_keys=True))
    return int(args.mode == "score" and args.require_90 and not output["gate_90"])


if __name__ == "__main__":
    sys.exit(main())
