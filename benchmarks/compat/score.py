"""Validate a complete paired site audit and score both manifests without fetching pages."""

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import BASELINE, MANIFEST, REVIEW, STRUCTURE, recovery_ids, reviewed_plan, sites, summarize


ERRORS = {"readiness_timeout", "cli_error", "unexpected_navigation", "process_timeout",
          "timeout", "adapter_error", "launch_failed"}
TRANSPORT = {"dns", "timeout", "certificate", "tls", "refused", "reset",
             "http_protocol", "encoding", "os_error"}
SKIPS = {"transport_or_encoding_error", "robots_too_many_rules", "robots_unsupported_pattern",
         "robots_invalid_delay", "robots_long_delay", "robots_denied", "non_public_address",
         "no_addresses", "encoded_response", "response_too_large", "robots_not_plain_text", "not_html"}


def digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def elapsed(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def valid_source(row):
    if "category" in row or "phase" in row:
        if (row.get("unavailable") != "transport_or_encoding_error" or row.get("category") not in TRANSPORT
                or row.get("phase") not in ("resolve", "robots", "document")):
            return False
    if "unavailable" not in row:
        return digest(row.get("sha256"))
    code = row["unavailable"]
    return "sha256" not in row and (code in SKIPS or re.fullmatch(r"(robots|document)_http_[1-9]\d\d", code))


def validate_checks(checks, versions, structure=False):
    """Every engine must record one result, even on launch or extraction failure."""
    if not isinstance(checks, dict) or checks.keys() != versions.keys():
        raise ValueError("Incomplete browser comparison")
    for name, check in checks.items():
        status = check["result"]
        fields = {"result"} if status == "launch_failed" else {"result", "elapsed_ms"}
        if structure and status == "read":
            fields = {"result", "matches", "nonempty", "text_sha256"}
        if set(check) != fields:
            raise ValueError(f"Unexpected fields in {name} result")
        if (status == "launch_failed") != (versions[name] is None):
            raise ValueError(f"Inconsistent launch status for {name}")
        if structure and status == "read":
            count, nonempty = check["matches"], check["nonempty"]
            if (type(count) is not int or type(nonempty) is not int
                    or not 0 <= nonempty <= count <= 100 or not digest(check["text_sha256"])):
                raise ValueError("Invalid ordered text fingerprint")
        elif status == "launch_failed":
            continue
        elif (status not in ERRORS and (structure or status not in {"pass", "no_match", "content_mismatch"})
              or not elapsed(check.get("elapsed_ms"))):
            raise ValueError(f"Invalid result for {name}")


def compare_text(checks):
    """All reference browsers must agree on a nonempty ordered extraction."""
    if len(checks) < 2:
        return "no_reference"
    if any(c["result"] != "read" for c in checks.values()):
        return "engine_error"

    def signature(item):
        return item["matches"], item["nonempty"], item["text_sha256"]

    references = {signature(c) for name, c in checks.items() if name != "dashdom"}
    if len(references) > 1:
        return "reference_disagreement"
    if signature(checks["dashdom"]) not in references:
        return "different"
    return "same" if checks["dashdom"]["nonempty"] else "empty"


def outcome(row, key="engines"):
    return row.get(key, row["engines"])["dashdom"]["result"]


def breakdown(manifest, rows, dimension):
    """Use the original selector and requested language even for unavailable sources."""
    result = {}
    for i, case in enumerate(manifest):
        stats = result.setdefault(case[dimension], dict(selected=0, available=0, frozen=0, reviewed=0))
        stats["selected"] += 1
        if i >= len(rows):
            continue
        row = rows[i]
        if "engines" in row:
            stats["available"] += 1
            stats["frozen"] += outcome(row) == "pass"
            stats["reviewed"] += outcome(row, "reviewed_engines") == "pass"
    return result


def transitions(rows):
    """Compare the original task only. New document bytes can change the answer."""
    prior = json.loads(BASELINE.read_text(encoding="utf-8"))["cases"]
    result = dict(same_bytes=0, changed_bytes=0, now_available=[], now_unavailable=[],
                  unavailable_both=0, same_bytes_changes=[], changed_bytes_changes=[])
    for old, new in zip(prior, rows, strict=True):
        name = new["id"]
        if "engines" in old and "engines" in new:
            key = "same_bytes" if old["sha256"] == new["sha256"] else "changed_bytes"
            result[key] += 1
            if outcome(old) != outcome(new):
                result[key + "_changes"].append(dict(id=name, before=outcome(old), after=outcome(new)))
        elif "engines" in new:
            result["now_available"].append(name)
        elif "engines" in old:
            result["now_unavailable"].append(name)
        else:
            result["unavailable_both"] += 1
    return result


def ratios(passed, available, total):
    """Unreachable pages never count as successes or as browser test failures."""
    return {
        "passed": passed,
        "among_available_pct": round(100 * passed / available, 2) if available else None,
        "among_selected_pct": round(100 * passed / total, 2),
        "at_least_90_pct_of_available": bool(available) and passed * 10 >= available * 9,
        "at_least_90_pct_of_selected": passed * 10 >= total * 9,
    }


def score(report, first=None):
    if not isinstance(report, dict):
        raise ValueError("Expected a report object")
    manifest = sites()
    excluded, updates = reviewed_plan(manifest)
    rows = report["cases"]
    names = report["versions"]
    recovery = report.get("collection") == "recovery-v1"
    fresh = report.get("collection") == "fresh-v1" or recovery
    if recovery:
        if not isinstance(first, dict) or first.get("collection") != "fresh-v1":
            raise ValueError("A recovery report requires --first with the complete original run")
        score(first)
        eligible = recovery_ids(first)
        if (not rows or len(eligible) != report["eligible"] or report["unattempted"] != eligible[len(rows):]
                or report["first_sha256"] != hashlib.sha256(json.dumps(first, sort_keys=True).encode()).hexdigest()
                or report["dashdom_sha256"] != first["dashdom_sha256"]
                or set(names) != set(first["versions"])):
            raise ValueError("Inconsistent recovery cohort or first-attempt digest")
        manifest = [c for c in manifest if c["id"] in eligible]
        streak = 0
        for row in rows:
            if streak >= 3:
                raise ValueError("Recovery continued after three consecutive transport failures")
            streak = streak + 1 if row.get("unavailable") == "transport_or_encoding_error" else 0
        if report["unattempted"] and streak != 3:
            raise ValueError("Early recovery exit without three consecutive transport failures")
    elif first is not None:
        raise ValueError("--first only applies to a separate recovery report")
    if fresh:
        started, finished = (datetime.fromisoformat(report[k]) for k in ("started_utc", "finished_utc"))
        if (report["structure_selector"] != STRUCTURE or not digest(report["dashdom_sha256"])
                or started.tzinfo is None or finished.tzinfo is None or finished < started):
            raise ValueError("Invalid fresh collection metadata")
    elif "collection" in report:
        raise ValueError("Unknown collection mode")
    carried = {} if fresh else excluded
    if (report["mode"] != "public_static_replay" or not isinstance(names, dict) or not names.get("dashdom")
            or any(v is not None and (not isinstance(v, str) or not v.strip()) for v in names.values())
            or report["manifest_sha256"] != hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
            or report["review_sha256"] != hashlib.sha256(REVIEW.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            or [r["id"] for r in rows] + report.get("unattempted", []) != [c["id"] for c in manifest]
            or (not recovery and "unattempted" in report)
            or report["carried_forward"] != len(carried)):
        raise ValueError("Expected a full paired report for the checked-in manifests")
    for r, c in zip(rows, manifest):
        name = r["id"]
        skipped = "unavailable" in r
        if (r["group"] != c["group"] or skipped == ("engines" in r)
                or r.get("carried_forward", False) is not (name in carried)
                or (name in carried and r.get("unavailable") != carried[name])
                or (name not in carried and not elapsed(r.get("collection_ms")))
                or not valid_source(r)
                or ("structure" in r) != (fresh and not skipped)
                or ("reviewed_engines" in r) != (name in updates and not skipped)):
            raise ValueError(f"Inconsistent case for {name}")
        if not skipped:
            for key in ("engines", "reviewed_engines", "structure"):
                if key in r:
                    validate_checks(r[key], names, key == "structure")
    tested = [r for r in rows if "engines" in r]
    result = {
        "selected": len(manifest),
        "unattempted": len(manifest) - len(rows),
        "carried_forward": len(carried),
        "attempted": len(rows) - len(carried),
        "unavailable": dict(Counter(r["unavailable"] for r in rows if "unavailable" in r)),
        "transport_details": dict(Counter(f"{r['phase']}_{r['category']}" if "phase" in r else "unspecified"
                                         for r in rows if r.get("unavailable") == "transport_or_encoding_error")),
        "newly_unavailable": dict(Counter(r["unavailable"] for r in rows
                                          if "unavailable" in r and r["id"] not in excluded)),
        "available": len(tested),
        "scope": "static_html_extraction",
        "broader_website_compatibility": "not_measured",
        "selected_passes_required": None if recovery else math.ceil(9 * len(rows) / 10),
    }
    if recovery:
        result.update(scope="separate_recovery_only", first_attempt_credit=0)
        del result["newly_unavailable"]
    for label, key, summary in [("frozen", "engines", "summary"),
                                ("reviewed", "reviewed_engines", "reviewed_summary")]:
        totals = summarize(rows, names, key)
        if totals != report[summary]:
            raise ValueError(f"Inconsistent {label} summary")
        result[label] = {
            "engines": {name: ratios(count["results"].get("pass", 0), len(tested), len(manifest))
                        for name, count in totals.items()},
            "disagreements": [
                r["id"] for r in tested
                if len({v["result"] for v in r.get(key, r["engines"]).values()}) > 1
            ] if len(names) > 1 else None,
        }
        if recovery:
            for metrics in result[label]["engines"].values():
                del metrics["at_least_90_pct_of_selected"], metrics["at_least_90_pct_of_available"]
        else:
            passed = result[label]["engines"]["dashdom"]["passed"]
            result[label]["dashdom_shortfall"] = max(0, result["selected_passes_required"] - passed)
    result["by_group"] = breakdown(manifest, rows, "group")
    result["by_requested_language"] = breakdown(manifest, rows, "language")
    result["by_original_selector"] = breakdown(manifest, rows, "selector")
    if fresh and not recovery:
        result["since_static_replay_2"] = transitions(rows)
    if fresh:
        statuses = {r["id"]: compare_text(r["structure"]) for r in tested}
        result["ordered_text"] = {
            "results": dict(Counter(statuses.values())),
            "exceptions": {name: value for name, value in statuses.items() if value != "same"},
            "dashdom_matches": sum(r["structure"]["dashdom"].get("matches", 0) for r in tested),
            "dashdom_nonempty": sum(r["structure"]["dashdom"].get("nonempty", 0) for r in tested),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--first", type=Path, help="Required first-attempt report when checking a recovery run")
    parser.add_argument("--require-90", choices=["frozen", "reviewed"],
                        help="Fail unless DashDOM passes at least 90 of all 100 selected cases")
    args = parser.parse_args()
    try:
        if args.first and args.require_90:
            parser.error("Recovery cannot demonstrate a first-attempt target")
        first = json.loads(args.first.read_bytes()) if args.first else None
        result = score(json.loads(args.report.read_bytes()), first)
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as error:
        parser.error(f"Cannot score report ({error})")
    print(json.dumps(result, indent=2))
    if args.require_90 and not result[args.require_90]["engines"]["dashdom"]["at_least_90_pct_of_selected"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
