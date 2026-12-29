"""Exercise local JavaScript workflows via DashDOM MCP and optional reference browsers."""

import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from interaction_cases import cases
from js_snapshots import digest
from run import engines, replay
from workflows import attempt


REFERENCES = ("chrome", "edge", "firefox")


def summarize(rows, versions):
    names = set(versions)
    if "dashdom" not in names or not names <= {"dashdom", *REFERENCES}:
        raise ValueError("Expected DashDOM and supported reference browsers")
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Expected distinct interaction cases")
    if any(names != set(row["engines"]) for row in rows):
        raise ValueError("Expected a result for every engine on every case")

    agreed = sum(all(versions.values()) and all(code == "pass" for code in row["engines"].values())
                 for row in rows)
    return dict(selected=len(rows),
                results={key: dict(Counter(row["engines"][key] for row in rows)) for key in versions},
                all_passed=agreed == len(rows),
                verified_by_all=agreed if len(names) > 1 else None,
                verified_by_all_four=agreed if names == {"dashdom", *REFERENCES} else None)


def run(args):
    # Bind the action and both expected states as well as the served bytes.
    plan = list(cases())
    inputs = [dict(task, sha256=digest(html)) for task, html in plan]
    report = dict(format="dashdom-local-interactions-v1", mode="local_examples",
                  started_utc=datetime.now(timezone.utc).isoformat(),
                  dashdom_sha256=digest(args.dashdom.read_bytes()),
                  suite_sha256=digest(json.dumps(inputs, sort_keys=True).encode()),
                  broader_website_compatibility="not_measured", public_corpus_credit=0, cases=[])
    with ExitStack() as stack:
        adapters = engines(args, stack)
        versions = {name: obj.version if obj else None for name, obj in adapters.items()}
        report["versions"] = versions
        server = stack.enter_context(replay())
        for index, ((task, html), spec) in enumerate(zip(plan, inputs), start=1):
            results = {key: attempt(server, adapter, key, task, html)
                       for key, adapter in adapters.items()}
            report["cases"].append(dict(id=task["id"], group=task["group"],
                                        sha256=spec["sha256"], engines=results))
            if args.progress:
                failures = [f"{name}={code}" for name, code in results.items() if code != "pass"]
                print(f"{index}/{len(plan)} {task['id']}", " ".join(failures) or "pass",
                      file=sys.stderr, flush=True)
    rows = report["cases"]
    report["summary"] = summarize(rows, versions)
    report["groups"] = {
        group: summarize([row for row in rows if row["group"] == group], versions)
        for group in dict.fromkeys(row["group"] for row in rows)
    }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", choices=REFERENCES, action="append")
    parser.add_argument("--chrome", type=Path, help="Optional local Chrome for Testing executable")
    parser.add_argument("--progress", action="store_true", help="Print each outcome to stderr")
    args = parser.parse_args()
    report = run(args)
    print(json.dumps(report, indent=2))
    return int(not report["summary"]["all_passed"])


if __name__ == "__main__":
    sys.exit(main())
