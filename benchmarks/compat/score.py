"""Validate a complete paired site audit and score both manifests without fetching pages."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import MANIFEST, REVIEW, reviewed_plan, sites, summarize


def ratios(passed, available, total):
    """Unreachable pages never count as successes or as browser test failures."""
    return {
        "passed": passed,
        "among_available_pct": round(100 * passed / available, 2) if available else None,
        "among_selected_pct": round(100 * passed / total, 2),
        "at_least_90_pct_of_available": bool(available) and passed * 10 >= available * 9,
        "at_least_90_pct_of_selected": passed * 10 >= total * 9,
    }


def score(report):
    manifest = sites()
    excluded, updates = reviewed_plan(manifest)
    rows = report["cases"]
    names = report["versions"]
    if (report["mode"] != "public_static_replay" or "dashdom" not in names
            or report["manifest_sha256"] != hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
            or report["review_sha256"] != hashlib.sha256(REVIEW.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            or [r["id"] for r in rows] != [c["id"] for c in manifest]
            or report["carried_forward"] != len(excluded)):
        raise ValueError("Expected a full paired report for the checked-in manifests")
    for r, c in zip(rows, manifest):
        name = r["id"]
        skipped = "unavailable" in r
        if (r["group"] != c["group"] or skipped == ("engines" in r)
                or bool(r.get("carried_forward")) != (name in excluded)
                or (name in excluded and r.get("unavailable") != excluded[name])
                or ("reviewed_engines" in r) != (name in updates and not skipped)):
            raise ValueError(f"Inconsistent case for {name}")
        if not skipped:
            if (set(r["engines"]) != set(names) or set(r.get("reviewed_engines", r["engines"])) != set(names)
                    or len(r["sha256"]) != 64):
                raise ValueError(f"Incomplete browser comparison for {name}")
    tested = [r for r in rows if "engines" in r]
    result = {
        "selected": len(rows),
        "carried_forward": len(excluded),
        "attempted": len(rows) - len(excluded),
        "newly_unavailable": dict(Counter(r["unavailable"] for r in rows
                                          if "unavailable" in r and not r.get("carried_forward"))),
        "available": len(tested),
    }
    for label, key, summary in [("frozen", "engines", "summary"),
                                ("reviewed", "reviewed_engines", "reviewed_summary")]:
        totals = summarize(rows, names, key)
        if totals != report[summary]:
            raise ValueError(f"Inconsistent {label} summary")
        result[label] = {
            "engines": {name: ratios(count["results"].get("pass", 0), len(tested), len(rows))
                        for name, count in totals.items()},
            "disagreements": [
                r["id"] for r in tested
                if len({v["result"] for v in r.get(key, r["engines"]).values()}) > 1
            ] if len(names) > 1 else None,
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--require-90", choices=["frozen", "reviewed"],
                        help="Fail unless DashDOM passes at least 90 of all 100 selected cases")
    args = parser.parse_args()
    try:
        result = score(json.loads(args.report.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.error(f"Cannot score report ({error})")
    print(json.dumps(result, indent=2))
    if args.require_90 and not result[args.require_90]["engines"]["dashdom"]["at_least_90_pct_of_selected"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
