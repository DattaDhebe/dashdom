"""Recompute the pinned release comparison using the frozen MCP benchmark."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
from report import analyze
from mcp_client import LP_SHA256, LIGHTPANDA
from protocol_smoke import unique_fields, require

RESULTS = HERE.parents[1] / "docs/results"
SAVED = RESULTS / "launch/paired-linux"
RAW = {
    "smoke": "3559e68c41b54efe55707cb52b43187153434db6c46b9dafa90ce85950764078",
    "paired": "5176f3c9a668737daec5f53de867899c2d33f5e17f22cba21ef58467d149bf13",
}
NAMES = {"dashdom": "DashDOM", "lightpanda": "Lightpanda"}


def read(folder, name):
    data = (folder / name / "raw.jsonl").read_bytes()
    require(sha256(data).hexdigest() == RAW[name], "Archived first attempts changed")
    return [json.loads(line, object_pairs_hook=unique_fields) for line in data.splitlines()]


def derive(smoke, paired):
    release = json.loads((RESULTS / "v2.1.1/packages.json").read_bytes())["executables"]["linux-x64"]
    pins = {"dashdom": ("dashdom 2.1.1", release), "lightpanda": (LIGHTPANDA, LP_SHA256)}
    for events, mode in ((smoke, "smoke"), (paired, "compare")):
        meta = events[0]
        require(meta["mode"] == mode and meta["system"] == "Linux" and meta["arch"] == "x86_64"
                and set(meta["binaries"]) == set(pins), "Wrong input or platform")
        for engine, (label, digest) in pins.items():
            binary = meta["binaries"][engine]
            require((binary["version"], binary["sha256"]) == (label, digest), "Different release")
        for row in events[1:]:
            if row["kind"] == "start":
                key = row["engine"]
                require(row["server"] == dict(name=key, version=pins[key][0].split()[-1]),
                        "MCP identity mismatch")
            elif row["kind"] == "stop":
                require(type(row["clean"]) is bool, "Invalid exit indicator")
            elif row["kind"] in ("sample", "parallel"):
                require(type(row["timeout"]) is bool and type(row["response_bytes"]) is int,
                        "Invalid sample counters")
    for key in ("platform", "cpu", "cpu_count", "limits", "python", "binaries", "sources", "harness", "cargo_lock"):
        require(smoke[0][key] == paired[0][key], "Smoke and trials used different inputs")
    check, comparison = analyze(smoke), analyze(paired)
    accepted = check["correct"] and comparison["accepted"]
    trials = []
    for index, trial in enumerate(comparison["trials"], 1):
        row = dict(trial=index, engines={}, p95_checks=trial["p95_checks"],
                   median_ratio=trial["median_ratio"], ci95=trial["ci95"], passed=trial["passed"])
        for key, totals in trial["totals"].items():
            calls = sum(len(r["calls"]) for r in paired if r["kind"] == "sample"
                        and r["trial"] == index and r["block"] > 0 and r["engine"] == key)
            metrics = {k: v for k, v in totals.items() if k != "estimated_tokens"}
            row["engines"][key] = dict(metrics, mcp_calls=calls,
                                       group_p95_ms={g: values[key]["p95_ms"] for g, values in trial["groups"].items()})
        trials.append(row)
    return dict(accepted=accepted, smoke_correct=check["correct"], correct=comparison["correct"],
                clean=comparison["clean"], failures=check["failures"] + comparison["failures"],
                missing_usage=comparison["missing_usage"], trials=trials,
                parallel_success_per_second=comparison["parallel_success_per_second"],
                binaries=paired[0]["binaries"], workload=paired[0]["workload"])


def table(report):
    lines = ["# Local Linux x64 paired reads", "",
             "| Trial | Engine | Correct | Median ms | p95 ms | Tasks/s | Peak KiB | MCP calls | Reply bytes |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for t in report["trials"]:
        for key, m in t["engines"].items():
            lines.append(f'| {t["trial"]} | {NAMES[key]} | {m["successes"]}/{m["samples"]} | '
                         f'{m["median_ms"]:.3f} | {m["p95_ms"]:.3f} | {m["success_per_second"]:.2f} | '
                         f'{m["peak_kib"] or "Unavailable"} | {m["mcp_calls"]:,} | {m["response_bytes"]:,} |')
    lines.extend(["", "Peak is the worker process high-water mark. Throughput uses the sum of task times.", "",
                  "| Trial | Group | DashDOM p95 ms | Lightpanda p95 ms | 5% guard |",
                  "| --- | --- | ---: | ---: | --- |"])
    for t in report["trials"]:
        a, b = (t["engines"][name]["group_p95_ms"] for name in NAMES)
        for group, ok in t["p95_checks"].items():
            lines.append(f'| {t["trial"]} | {group} | {a[group]:.3f} | {b[group]:.3f} | {"Pass" if ok else "Fail"} |')
    if report["accepted"]:
        lines.extend(["", "| Trial | Median paired block ratio | 95% bootstrap interval | Less time |",
                      "| --- | ---: | ---: | ---: |"])
        for t in report["trials"]:
            low, high = t["ci95"]
            lines.append(f'| {t["trial"]} | {t["median_ratio"]:.4f} | {low:.4f}–{high:.4f} | '
                         f'{100 * (1 - t["median_ratio"]):.1f}% |')
    else:
        lines.extend(["", "Comparison withheld. Review the first attempts, missing usage and timing checks."])
    return "\n".join(lines) + "\n"


def replay(folder=SAVED, write=False):
    report = derive(read(folder, "smoke"), read(folder, "paired"))
    for name, contents in (("report.json", json.dumps(report, indent=2) + "\n"), ("table.md", table(report))):
        path = folder / name
        if write:
            path.write_text(contents, encoding="utf-8", newline="\n")
        else:
            require(path.read_text(encoding="utf-8") == contents, "Stale paired " + name)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="Only regenerate the derived table and JSON")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    print(json.dumps(replay(write=args.write)))
