"""Check a complete paired run and compare individual results to a baseline."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import DIGEST, VERSION, unique, validate

CLIENTS = ("python", "node")


def load_report(path, engine="dashdom"):
    ids, _ = validate()
    report = json.loads(Path(path).read_bytes(), object_pairs_hook=unique)
    if (report["engine"] != engine or report["manifest"] != "v1" or
            report["sha256"] != DIGEST or report["playwright"] != VERSION or
            not re.fullmatch("[0-9a-f]{64}", report["binary_sha256"])):
        raise ValueError("matrix identity mismatch")
    if (report["incomplete_clients"] != {} or report["untested"] != [] or
            report["defined"] != len(ids) or report["paired"] != len(ids)):
        raise ValueError("incomplete matrix run")
    results = report["results"]
    if set(results) != set(CLIENTS):
        raise ValueError("both clients required")
    for client in CLIENTS:
        if (set(results[client]) != set(ids) or
                set(results[client].values()) - {"pass", "fail", "client-error"}):
            raise ValueError(f"unexpected {client} results")
    count = sum(all(results[k][op] == "pass" for k in CLIENTS) for op in ids)
    if count != report["passed_in_both"]:
        raise ValueError("incorrect paired score")
    if engine == "chromium" and count != len(ids):
        raise ValueError("reference mismatch")
    return report


def regressions(base, current):
    return [f"{client}/{op}" for client in CLIENTS
            for op, result in base["results"][client].items()
            if result == "pass" and current["results"][client][op] != "pass"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--require-target", action="store_true", help="require at least 90 percent in both clients")
    args = parser.parse_args()
    current = load_report(args.report)
    passed, total = current["passed_in_both"], current["defined"]
    print(f"{passed}/{total} passed in both clients ({100*passed/total:.1f}%)")
    if args.baseline:
        lost = regressions(load_report(args.baseline), current)
        if lost:
            print("Lost coverage on " + ", ".join(lost), file=sys.stderr)
            return 1
    return int(args.require_target and 10*passed < 9*total)


if __name__ == "__main__":
    sys.exit(main())
