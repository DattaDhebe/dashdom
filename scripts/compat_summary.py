"""Validate selected historical compatibility reports offline. Markdown links assume docs/."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs/results"
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "benchmarks/compat")]
import check_read_dashboard
import interactions
import live_workflows
import roster
import score
import web_api
import wpt_encoding

sys.path.insert(0, str(ROOT / "integrations/cdp/matrix"))
import results as matrix

ENGINES = roster.ENGINES
LABELS = dict(dashdom="DashDOM", chrome="Chrome", edge="Edge", firefox="Firefox")
LOCAL = {
    "interactions": ("interactions/windows-57.json", "Named control interactions", 57),
    "web-api": ("web-api/after.json", "MutationObserver and Response", 16),
    "components": ("web-api/components.json", "Custom elements", 8),
    "definition": ("web-api/definition-after.json", "Custom element promise timing", 4),
    "data": ("web-api/data-after.json", "Storage, UTF-8 and response readers", 24),
    "history": ("web-api/history.json", "SPA history", 8),
    "indexed": ("web-api/indexed.json", "IndexedDB", 8),
    "locale": ("web-api/locale-after.json", "Locale identifiers", 10),
    "encoding": ("web-api/wpt-encoding.json", "WPT Encoding in window documents", 17),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def four_engines(report):
    versions = report["versions"]
    require(set(versions) == set(ENGINES) and all(isinstance(v, str) and v.strip() for v in versions.values()),
            "Expected versions for all four engines")
    require(score.digest(report["dashdom_sha256"]), "Missing binary digest")


def static_reads(base):
    source = "v1.0.0/first.json"
    report = roster.read(base / source)
    four_engines(report)
    audit = score.score(report)
    require(report["collection"] == "fresh-v1" and audit["attempted"] == audit["selected"] == 100,
            "Expected the complete first-attempt static replay")
    result = dict(source=source, selected=audit["selected"], available=audit["available"])
    for name, key in (("original", "engines"), ("reviewed", "reviewed_engines")):
        # Only tasks with revised expectations have a second set of engine outcomes.
        checks = [row.get(key, row["engines"]) for row in report["cases"] if "engines" in row]
        result[name] = dict(dashdom=sum(c["dashdom"]["result"] == "pass" for c in checks),
                            shared=sum(all(c[e]["result"] == "pass" for e in ENGINES) for c in checks))
    return result


PUBLIC_RUNS = {
    "strict": ("baseline", "strict", "v1.0.0 strict"),
    "recover": ("recovery", "recover", "v1.0.0 recovery"),
    "ac42533": ("ac42533", "recover", "v2 preview recovery"),
    "988061b": ("988061b", "recover", "v2.0.1 recovery"),
    **{name: (name, run.policy, f"Development {name}")
       for name, run in check_read_dashboard.RUNS.items() if run.development},
}


def script_reads(base, run):
    name, policy, _ = PUBLIC_RUNS[run]
    source = f"web-reads/{name}.json"
    path = base / source
    report = roster.read(path)
    require(report == check_read_dashboard.validate(path, policy), "Inconsistent read report")
    require(score.digest(report["binary_sha256"]) and re.fullmatch("[a-f0-9]{40}", report["github_sha"]),
            "Missing scripted read build identity")
    read_outcomes = {"matched", "partial_match", "text_mismatch", "lost_match", "selector_missing"}
    for row in report["cases"]:
        result = row["result"]
        access = {"access_error", "access_request", "access_policy", "access_navigation", "worker_timeout",
                  "access_network", "access_crawl", "access_http", "access_input"}
        require(result in read_outcomes | live_workflows.ERRORS | access
                | {"robots_denied", "no_page", "redirect", "other_error"}, "Unknown public read outcome")
        require(("matches" in row) == (result in read_outcomes), "Missing or unexpected extraction count")
        if result not in access:
            roster.number(row["subrequests"], 8)
            for key in ("robots", "denied", "over_budget"):
                roster.number(row[key], 65535)
        if "static_match" in row:
            require(type(row["static_match"]) is bool and type(row["initialized"]) is bool
                    and ("exceptions" in row) == (policy == "recover"), "Invalid HTML control")
            roster.number(row["candidates"], 1_000_000)
            if policy == "recover":
                for key in ("exceptions", "blocked_sources", "failed_sources"):
                    roster.number(row[key], 64)
        if result in read_outcomes:
            roster.number(row["matches"], 100)
            require("static_match" in row and 200 <= row["http"] < 300 and row["initialized"],
                    "Missing control or invalid completed read")
    counts = report["summary"]
    require(counts["planned"] == 100, "Expected all 100 public reads")
    return dict(source=source, version=report["version"], policy=policy,
                selected=counts["planned"], controls=counts["pages_with_control"],
                clean=counts["matched"], partial=counts.get("partial_matches", 0),
                clean_only_after_scripts=counts["appeared_after_scripts"])


def fixture_rows(name, report):
    """Rebuild the ordered case definitions without a worker, browser or external data."""
    if name == "encoding":
        files = wpt_encoding.FILES
        require(report["format"] == "dashdom-wpt-encoding-v1" and report["realm"] == "window"
                and report["revision"] == wpt_encoding.REVISION and report["source"] == wpt_encoding.SOURCE
                and report["sha256"] == {path: entry[0] for path, entry in files.items()},
                "Encoding input pins changed")
        return [dict(id=f"{path}#{i}", name=title) for path, (_, titles) in files.items()
                for i, title in enumerate(titles, 1)]

    fixtures = list((interactions.cases if name == "interactions" else web_api.SUITES[name])())
    require(report["format"] == f"dashdom-local-{name}-v1"
            and report["suite_sha256"] == web_api.suite_hash(fixtures), "Fixture suite changed")
    if name == "interactions":
        require(report["mode"] == "local_examples" and report["broader_website_compatibility"] == "not_measured",
                "Wrong interaction scope")
        return [dict(id=task["id"], group=task["group"], sha256=interactions.digest(html))
                for task, html in fixtures]
    return [dict(id=task["id"]) for task, _ in fixtures]


def local_suite(base, name):
    source, label, total = LOCAL[name]
    report = roster.read(base / source)
    four_engines(report)
    require(type(report["public_corpus_credit"]) is int and report["public_corpus_credit"] == 0,
            "Local reports cannot earn website credit")
    rows = report["cases"]
    expected = fixture_rows(name, report)
    require(len(rows) == len(expected) == total, "Incomplete local suite")
    codes = {"pass", "launch_failed", "control_failed", "unexpected_navigation"}
    if name == "encoding":
        codes.update("missing duplicate_output wrong_count invalid_result assertion_failed exception "
                     "read_failed request_count already_present".split())
    elif name == "interactions":
        codes.update("control_request_count action_request_count wrong_initial_state wrong_final_state "
                     "already_static action_failed".split())
    else:
        codes.update(score.ERRORS | {"request_count", "already_present", "content_mismatch", "no_match"})
    for row, case in zip(rows, expected, strict=True):
        require(row == dict(case, engines=row["engines"]) and set(row["engines"]) == set(ENGINES)
                and all(status in codes for status in row["engines"].values()), "Invalid local observation")

    versions = report["versions"]
    counts = interactions.summarize(rows, versions)
    require(roster.digest(counts) == roster.digest(report["summary"]), "Inconsistent local totals")
    if name == "interactions":
        groups = {group: interactions.summarize([r for r in rows if r["group"] == group], versions)
                  for group in {case["group"] for case in expected}}
        require(roster.digest(groups) == roster.digest(report["groups"]), "Inconsistent interaction groups")
    return dict(source=source, label=label, selected=total, shared=counts["verified_by_all_four"],
                passed={e: counts["results"][e].get("pass", 0) for e in ENGINES},
                exceptions={r["id"]: r["engines"] for r in rows if set(r["engines"].values()) != {"pass"}})


def paired(base):
    result = {}
    for engine in ("dashdom", "chromium"):
        source = f"playwright/{engine}.json"
        report = matrix.load_report(base / source, engine)
        require(report["defined"] == 117, "Unexpected Playwright denominator")
        result[engine] = dict(source=source, selected=report["defined"], paired=report["passed_in_both"],
                              exceptions=sorted({op for client in report["results"].values()
                                                 for op, outcome in client.items() if outcome != "pass"}))
    return result


def summary(base=RESULTS):
    roster.legacy()  # Verify the reviewed selector list and the original read policy together.
    return dict(schema=1, scope="historical_reports", broader_website_compatibility="unverified",
                static=static_reads(base), scripted={k: script_reads(base, k) for k in PUBLIC_RUNS},
                local={name: local_suite(base, name) for name in LOCAL}, playwright=paired(base))


def markdown(data):
    audit = data["static"]
    lines = [
        "# Compatibility evidence", "",
        "These historical runs used different builds and tasks. The broader 90% website target remains unverified.",
        "", "## Public reads", "",
        f"The [v1.0.0 static replay](results/{audit['source']}) obtained {audit['available']} of "
        f"{audit['selected']} pages. All four engines passed the same {audit['original']['shared']} "
        f"original checks and {audit['reviewed']['shared']} reviewed checks. Both counts keep unavailable "
        "pages in the denominator. JavaScript was disabled.", "",
        "Each DashDOM run fetched fresh responses for the same 100 sites. "
        "Each HTML control used the response from its own scripted read.", "",
        "| Build and policy | HTML controls | Clean matches | Partial matches | Clean matches absent from HTML |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, row in data["scripted"].items():
        n = row["selected"]
        label = PUBLIC_RUNS[name][2]
        lines.append(f"| [{label}](results/{row['source']}) | {row['controls']}/{n} | {row['clean']}/{n} "
                     f"| {row['partial']}/{n} | {row['clean_only_after_scripts']}/{n} |")
    lines += [
        "", "A clean match found the phrase without a recorded script issue. "
        "Partial matches found it despite an issue and stay out of the clean count. "
        "The v2.0.1 run used wider diagnostics for failed module dependencies, delayed script failures "
        "and startup listener errors. Both reporting coverage and live responses can change the counts. "
        "These runs tested text retrieval only. "
        "The [300-workflow study](../benchmarks/compat/ROSTER.md) needs separate first attempts with all four engines.",
        "", "## Local checks", "",
        "Each row counts matches to a fixed expectation. The last column counts cases passed by every engine. "
        "These tests contribute zero public website results.", "",
        "| Suite | DashDOM | Chrome | Edge | Firefox | All four |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in data["local"].values():
        values = [row["passed"][engine] for engine in ENGINES] + [row["shared"]]
        lines.append(f"| [{row['label']}](results/{row['source']}) | "
                     + " | ".join(f"{n}/{row['selected']}" for n in values) + " |")
    for row in data["local"].values():
        for case, outcomes in row["exceptions"].items():
            missed = [LABELS[e] for e in ENGINES if outcomes[e] != "pass"]
            engines = " and ".join(missed) if len(missed) < 3 else ", ".join(missed[:-1]) + " and " + missed[-1]
            lines += ["", f"{engines} differed from the expected result for `{case}`."]
    lines += ["", "## Playwright", "", "Each non-rendering operation requires a pass in both Python and Node.js.", ""]
    for key, label in (("dashdom", "DashDOM bridge"), ("chromium", "Chrome for Testing")):
        row = data["playwright"][key]
        text = f"- [{label}](results/{row['source']}) passed {row['paired']}/{row['selected']} operations."
        if row["exceptions"]:
            text += " Outstanding operations include " + ", ".join(f"`{k}`" for k in row["exceptions"]) + "."
        lines.append(text)
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markdown", action="store_true", help="Print a page for the docs directory")
    parser.add_argument("--check", type=Path, help="Require a saved file to match the output")
    args = parser.parse_args(argv)
    try:
        data = summary()
        text = markdown(data) if args.markdown else json.dumps(data, indent=2) + "\n"
        if args.check:
            require(args.check.read_text(encoding="utf-8") == text, "Compatibility summary is stale")
        else:
            sys.stdout.write(text)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError) as exc:
        parser.error(f"Cannot verify compatibility evidence ({exc})")


if __name__ == "__main__":
    main()
