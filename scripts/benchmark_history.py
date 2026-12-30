"""Replay saved browser comparisons and verify the separate hosted launch series offline.

Build times are warm block durations. Ratios divide each browser median by
that build's DashDOM median. Private bytes come from a separate sampled run.
Hosted launch and idle figures cover five samples per runner with no page
open. Nearest-rank p95 is the maximum for five observations.
"""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs/results"
sys.path.insert(0, str(ROOT / "scripts"))
from check_release import TARGETS_BELOW
from render_browsers import LABELS
import render_hosted
from replay_windows_build import ENGINES, verified

COMMIT = "https://github.com/DattaDhebe/dashdom/commit/"
SYSTEMS = {
    "Linux x64": ("Linux", "x86_64"), "Linux ARM64": ("Linux", "aarch64"),
    "macOS x64": ("Darwin", "x86_64"), "macOS ARM64": ("Darwin", "arm64"),
    "Windows x64": ("Windows", "AMD64"), "Windows ARM64": ("Windows", "ARM64"),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(items):
    obj = dict(items)
    require(len(items) == len(obj), "Duplicate JSON field")
    return obj


def build(folder):
    key = folder.name.removeprefix("engine-")
    require(re.fullmatch("[a-f0-9]{7,12}", key), "Invalid build folder")
    links = set(re.findall(re.escape(COMMIT) + key + r"[a-f0-9]+\b",
                           (folder / "README.md").read_text(encoding="utf-8")))
    require(len(links) == 1 and len(next(iter(links))) == len(COMMIT) + 40,
            "Expected one matching full source commit")
    # Replay verifies the complete task schedule, answers, request counts,
    # raw log hashes, both summaries and matching binary identities.
    timing, memory = verified(folder)
    host = timing["host"]
    when = datetime.fromisoformat(host["recorded_utc"])
    require(when.utcoffset() == timedelta(0) and host["os"].startswith("Windows-11-")
            and host["cpu"].startswith(("Intel64 ", "AMD64 ")), "Unexpected Windows measurement host")
    baseline = timing["results"]["dashdom"]["block"]["median_ms"]
    browsers = []
    for engine in ENGINES:
        info = timing["browsers"][engine]
        version = info.get("product_version") or info["version"]
        require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version)
                and re.fullmatch("[a-f0-9]{64}", info["sha256"]), "Invalid browser identity")
        stats = timing["results"][engine]["block"]
        browsers.append(dict(key=engine, label=LABELS[engine], version=version,
                             median_ms=stats["median_ms"], p95_ms=stats["p95_ms"],
                             ratio=stats["median_ms"] / baseline,
                             peak_private_bytes=memory["peak_private_bytes"].get(engine)))
    prefix = f"results/{folder.name}"
    return dict(key=key, source=prefix + "/timing/report.json", memory_source=prefix + "/memory/report.json",
                link=links.pop(), runner="Windows 11 x64", recorded_utc=when.isoformat(timespec="microseconds"),
                blocks=timing["measured_blocks"], tasks_per_block=timing["tasks_per_block"], browsers=browsers)


def release(folder):
    report = json.loads((folder / "hosted.json").read_bytes(), object_pairs_hook=unique)
    version = report["version"]
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) and folder.name == "v" + version
            and report["environment"] == "GitHub-hosted runners"
            and re.fullmatch("[0-9a-f]{40}", report["commit"]), "Invalid hosted release identity")
    rows = report["results"]
    if version in ("0.7.0", "0.8.0"):
        # These reports predate the common renderer. Preserve the samples
        # and jobs while translating the original labels and runner order.
        aliases = {"Intel Mac": "macOS x64", "Apple silicon": "macOS ARM64"}
        for row in rows:
            row["runner"] = aliases.get(row["runner"], row["runner"])
        rows.sort(key=lambda r: list(render_hosted.PLATFORMS).index(r["runner"]))
    require(len({r["job"] for r in rows}) == len(rows), "Repeated runner job")
    # The hosted verifier binds six exact runners, targets, job URLs,
    # memory metrics, idle delay and both medians to the five samples.
    runners = []
    for row, checked in zip(rows, render_hosted.rows(report), strict=True):
        runner, job, times, median_ms, _, _ = checked
        m = row["measurement"]
        require((m["system"], m["architecture"]) == SYSTEMS[runner] and m["build_label"] == "release"
                and m["startup_scope"] == "process launch through MCP initialize and tools/list",
                "Inconsistent runner or startup scope")
        for sample in m["samples"]:
            require(all(type(sample[k]) is int and sample[k] > 0 for k in ("startup_ns", "idle_resident_bytes")),
                    "Invalid launch sample")
        metrics = m["metrics"]
        require(type(metrics["executable_bytes"]) is int and metrics["executable_bytes"] > 0
                and m["targets_strictly_below"] == TARGETS_BELOW
                and set(m["met"]) == set(TARGETS_BELOW)
                and all(m["met"][k] is (metrics[k] < target) for k, target in TARGETS_BELOW.items()),
                "Inconsistent release measurements")
        runners.append(dict(runner=runner, job=job, release_target=row["release_target"],
                            startup_median_ms=median_ms, startup_p95_ms=max(times),
                            idle_resident_median_bytes=metrics["idle_resident_median_bytes"],
                            idle_resident_p95_bytes=max(s["idle_resident_bytes"] for s in m["samples"]),
                            idle_metric=m["idle_metric"], executable_bytes=metrics["executable_bytes"]))
    return dict(key=version, source=f"results/{folder.name}/hosted.json", link=report["run"],
                commit=report["commit"], samples=5, idle_delay_ms=200, pages_loaded=0, runners=runners)


def history(base=RESULTS):
    builds = [build(folder) for folder in base.glob("engine-*")
              if (folder / "timing").exists() or (folder / "memory").exists()]
    releases = [release(path.parent) for path in base.glob("v*/hosted.json")]
    require(builds and releases, "Missing build or release history")
    builds.sort(key=lambda item: (item["recorded_utc"], item["key"]))
    releases.sort(key=lambda item: tuple(map(int, item["key"].split("."))))
    require(len({row["link"] for row in releases}) == len(releases), "Repeated hosted run")
    return dict(schema=1, builds=builds, releases=releases)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path, help="Verify that a saved JSON export is current")
    args = parser.parse_args(argv)
    try:
        data = json.dumps(history(), separators=(",", ":"), allow_nan=False) + "\n"
        if args.check:
            require(args.check.read_text(encoding="utf-8") == data, "Stale benchmark history")
        else:
            sys.stdout.write(data)
    except (OSError, EOFError, zlib.error, ValueError, KeyError, IndexError, TypeError, AttributeError,
            StopIteration, OverflowError) as exc:
        parser.error(f"Could not verify benchmark history ({exc})")


if __name__ == "__main__":
    main()
