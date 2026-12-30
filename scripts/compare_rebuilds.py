"""Compare native executable digests from two hosted builds of one commit."""
import argparse
from pathlib import Path
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_hosted import rows


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(data):
    require(re.fullmatch(r"[a-f0-9]{40}", data["commit"]), "expected a Git commit")
    list(rows(data))
    for item in data["results"]:
        m = item["measurement"]
        require(m["build_label"] == "release", "expected optimized builds")
        size = m["metrics"]["executable_bytes"]
        require(type(size) is int and size > 0, "missing executable size")
    require(len(job_ids(data)) == len(data["results"]), "duplicate job")


def job_ids(data):
    return {r["job"].rsplit("/", 1)[-1] for r in data["results"]}


def compare(first, second):
    for data in [first, second]:
        validate(data)
    require(first["commit"] == second["commit"] and first["version"] == second["version"],
            "source revision or version differs")
    require(first["run"] != second["run"] and not job_ids(first) & job_ids(second),
            "expected separate workflow runs and jobs")
    platforms = []
    for a, b in zip(first["results"], second["results"], strict=True):
        left, right = a["measurement"], b["measurement"]
        require(all(left[key] == right[key] for key in ("system", "architecture")),
                "target system or architecture differs")
        same = left["executable_sha256"] == right["executable_sha256"]
        sizes = [m["metrics"]["executable_bytes"] for m in [left, right]]
        require(not same or sizes[0] == sizes[1], "matching digest with inconsistent size")
        platforms.append(dict(runner=a["runner"], same_bytes=same, sizes=sizes,
                              sha256=[left["executable_sha256"], right["executable_sha256"]],
                              jobs=[a["job"], b["job"]]))
    return dict(version=first["version"], commit=first["commit"],
                matches=sum(row["same_bytes"] for row in platforms), platforms=platforms)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate key")
    return result


def load(path):
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    require(len(raw) <= 1024 * 1024, "report too large")
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--check", type=Path, help="compare the generated report with a saved copy")
    parser.add_argument("--require-all", action="store_true", help="fail on any differing executable")
    args = parser.parse_args()
    result = compare(load(args.first), load(args.second))
    text = json.dumps(result, indent=2) + "\n"
    if args.check:
        require(args.check.read_text(encoding="utf8") == text, "report differs")
        print(f"{result['version']}: {result['matches']}/{len(result['platforms'])} executable hashes match")
    else:
        sys.stdout.buffer.write(text.encode("utf8"))
    if args.require_all:
        require(result["matches"] == len(result["platforms"]), "at least one executable differs")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
        sys.exit(f"Cannot verify rebuild: {exc}")
