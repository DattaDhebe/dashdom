"""Compare optimized DashDOM builds on Windows. Replay offline with Python 3.11+."""
import argparse
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import re
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_memory import sample
from browser_bench import ROOT, digest
from measure_replies import SIDES, cases, require
from mcp_client import PROTOCOL, TIMEOUT_MS, Worker
from report import interval, percentile, valid
from workload import BLOCKS, FROZEN_SHA256, GROUPS, SEEDS, Site, schedule, workload_digest


def harness():
    sources = ("scripts/compare_builds.py", "scripts/browser_memory.py", "scripts/browser_bench.py",
               "scripts/measure_replies.py", "benchmarks/mcp_client.py", "benchmarks/report.py",
               "benchmarks/workload.py", "benchmarks/windows_usage.py")
    return {p: hashlib.sha256((ROOT / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in sources}


def plan():
    # Two resident workers for timing. Reverse launch order in the second trial.
    # For memory only one worker runs at a time. Never mix sampling into timing.
    for phase in ("time", "memory"):
        for i, seed in enumerate(SEEDS):
            order = SIDES if i == 0 else SIDES[::-1]
            for sides in ([order] if phase == "time" else [(side,) for side in order]):
                yield phase, seed, sides


def tasks(seed, sides):
    if len(sides) == 2:
        yield from cases(seed)
    else:
        for block, _, batch in schedule(seed):
            for task in batch:
                yield block, sides[0], task


@contextmanager
def launch(path, fingerprint):
    worker = Worker("dashdom", path, sys.stderr)
    try:
        hello = worker.handshake()
        require(hello["protocol"] == PROTOCOL and hello["server"] == fingerprint["server"],
                "MCP identity changed")
        yield worker
    finally:
        require(worker.close(), "Worker did not exit cleanly")


def collect(paths, output):
    import psutil

    builds = {}
    for side, path in paths.items():
        worker = Worker("dashdom", path, sys.stderr)
        try:
            builds[side] = dict(sha256=digest(path), server=worker.handshake()["server"])
        finally:
            require(worker.close(), "Discovery failed to close")
    require(builds["baseline"]["sha256"] != builds["candidate"]["sha256"], "Identical builds")
    with gzip.open(output, "xt", encoding="utf-8", newline="\n") as stream:
        def emit(**row):
            stream.write(json.dumps(row, separators=(",", ":")) + "\n")

        emit(kind="paired-builds-v1", started_utc=datetime.now(timezone.utc).isoformat(),
             host=platform.platform(), python=platform.python_version(), psutil=psutil.__version__,
             builds=builds, sources=harness(), workload=FROZEN_SHA256, timeout_ms=TIMEOUT_MS)
        for phase, seed, sides in plan():
            print(phase, seed, *sides, file=sys.stderr, flush=True)
            emit(kind="start", phase=phase, seed=seed, sides=sides)
            count = 0
            with Site() as site, ExitStack() as stack:
                workers = {s: stack.enter_context(launch(paths[s], builds[s])) for s in sides}
                if phase == "memory":
                    root = psutil.Process(workers[sides[0]].proc.pid)
                for block, side, task in tasks(seed, sides):
                    row = workers[side].measure(task, site)
                    if phase == "memory":
                        row["private_bytes"], row["exited"] = sample(root)
                    count += len(row["requests"])
                    emit(kind="task", block=block, side=side, **row)
                    require(valid(row), f"{phase} {seed}/{block} {side} {task.name} failed")
            require(count == len(site.requests), "Unattributed requests")
            emit(kind="stop", requests=count)
    require(all(digest(paths[side]) == info["sha256"] for side, info in builds.items()),
            "Executable changed during the run")


def timings(values):
    return dict(median_ms=median(values) / 1e6, p95_ms=percentile(values, 0.95) / 1e6)


def summarize(events):
    header = next(events)
    require(header["kind"] == "paired-builds-v1" and header["sources"] == harness()
            and header["workload"] == FROZEN_SHA256 and header["timeout_ms"] == TIMEOUT_MS,
            "Harness, workload or deadline changed")
    builds = header["builds"]
    require(set(builds) == set(SIDES) and len({v["sha256"] for v in builds.values()}) == 2
            and all(re.fullmatch("[0-9a-f]{64}", v["sha256"]) and v["server"]["version"]
                    for v in builds.values()), "Expected two identified executables")
    rounds, sizes = defaultdict(list), defaultdict(list)
    groups = {s: defaultdict(list) for s in SIDES}
    trials = []
    for phase, seed, sides in plan():
        require(next(events) == dict(kind="start", phase=phase, seed=seed, sides=list(sides)),
                "Unexpected start order")
        totals = {s: [0] * BLOCKS for s in sides}
        count = 0
        for block, side, task in tasks(seed, sides):
            row = next(events)
            require((row["kind"], row["engine"], row["side"], row["block"], row["name"], row["seed"])
                    == ("task", "dashdom", side, block, task.name, task.seed)
                    and type(row["elapsed_ns"]) is int and valid(row), "Invalid task or order")
            count += len(row["requests"])
            if phase == "memory":
                parts = row["private_bytes"]
                require(row["exited"] == 0 and len(parts) == 1 and type(parts[0]) is int and parts[0] > 0,
                        "Expected a single live DashDOM process")
                if block:
                    sizes[side].append(parts[0])
            else:
                require("private_bytes" not in row and "exited" not in row, "Mixed measurement phases")
                if block:
                    totals[side][block - 1] += row["elapsed_ns"]
                    groups[side][task.group].append(row["elapsed_ns"])
        require(next(events) == dict(kind="stop", requests=count), "Unclean stop or request mismatch")
        if phase == "time":
            for s in SIDES:
                rounds[s].extend(totals[s])
            ratios = [b / a for a, b in zip(totals["baseline"], totals["candidate"])]
            trials.append(dict(seed=seed, median_ratio=median(ratios),
                               bootstrap_95=interval(ratios, seed + 1),
                               candidate_wins=sum(x < 1 for x in ratios)))
    require(next(events, None) is None, "Trailing records")
    results = {s: dict(rounds=len(rounds[s]), **timings(rounds[s]),
                       tasks={g: timings(groups[s][g]) for g in GROUPS},
                       private_samples=len(sizes[s]), max_private_bytes=max(sizes[s])) for s in SIDES}
    return dict(run=header, trials=trials, results=results)


def replay(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return summarize(map(json.loads, stream))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path)
    action.add_argument("--replay", type=Path)
    for side in SIDES:
        parser.add_argument("--" + side, type=Path)
    args = parser.parse_args()
    require(workload_digest() == FROZEN_SHA256, "Frozen workload changed")
    if args.out:
        if sys.platform != "win32" or not (args.baseline and args.candidate):
            parser.error("Measurement requires Windows and two executable paths")
        collect({s: getattr(args, s).resolve(strict=True) for s in SIDES}, args.out)
    elif args.baseline or args.candidate:
        parser.error("Offline replay takes no executable arguments")
    try:
        print(json.dumps(replay(args.out or args.replay), indent=2))
    except (KeyError, StopIteration, TypeError, ValueError, EOFError, OSError) as exc:
        parser.error(f"Invalid paired report ({type(exc).__name__}) {exc}")


if __name__ == "__main__":
    main()
