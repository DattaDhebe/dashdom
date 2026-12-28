"""Compare warm automation tasks on one Windows host. Replay requires only Python."""

from collections import defaultdict
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import argparse
import gzip
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "benchmarks"), str(ROOT / "scripts")]
from desktop_adapter import solve
from mcp_client import TIMEOUT_MS, Worker, dashdom
from workload import BLOCKS, FROZEN_SHA256, GROUPS, SEEDS, TASKS, Site, schedule, workload_digest

ENGINES = ("dashdom", "chrome", "edge", "brave", "firefox", "webkit")
SOURCES = ("scripts/browser_bench.py", "scripts/desktop_adapter.py",
           "benchmarks/mcp_client.py", "benchmarks/workload.py")


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def source_hashes():
    return {s: hashlib.sha256((ROOT / s).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for s in SOURCES}


def blocks(seed, engines):
    # Each complete rotation places each browser in each position once.
    order = list(engines)
    rng = random.Random(seed)
    for block, _, tasks in schedule(seed):
        if block and (block - 1) % len(order) == 0:
            rng.shuffle(order)
        yield block, tuple(order), tasks
        if block:
            order = order[1:] + order[:1]


def file_version(path):
    if sys.platform != "win32":
        return None
    return subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "(Get-Item -LiteralPath $env:BROWSER_FILE).VersionInfo.ProductVersion"],
        env=dict(os.environ, BROWSER_FILE=str(path)), text=True, timeout=30,
    ).strip()


@contextmanager
def launch(pw, engine, paths):
    if engine == "dashdom":
        exe = paths[engine]
        worker = Worker(engine, exe, sys.stderr)
        try:
            init = worker.handshake()
            info = dict(version=init["server"]["version"], sha256=digest(exe),
                        protocol=init["protocol"], tools=init["tools"])

            def run(task, url, start):
                worker.deadline = start + TIMEOUT_MS * 1_000_000
                worker.calls = []
                return dashdom(worker.call, task, url)

            yield info, run
        finally:
            if not worker.close():
                raise RuntimeError("MCP worker did not exit cleanly")
        return

    if engine in ("firefox", "webkit"):
        kind = getattr(pw, engine)
        exe = Path(kind.executable_path)
        browser = kind.launch(headless=True)
    else:
        exe = paths[engine]
        browser = pw.chromium.launch(executable_path=exe, headless=True, chromium_sandbox=True)
    try:
        info = dict(version=browser.version, sha256=digest(exe), executable=exe.name)
        if engine in ("firefox", "webkit"):
            info["build"] = next(part for part in exe.parts if part.startswith(engine + "-"))
        else:
            info["product_version"] = file_version(exe)
        page = browser.new_page()
        page.set_default_timeout(TIMEOUT_MS)
        yield info, lambda task, url, start: solve(page, url, task)
    finally:
        browser.close()


def trial(pw, stream, seed, engines, paths, smoke):
    def write(**event):
        stream.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")

    with Site() as site, ExitStack() as stack:
        workers = {}
        for engine in engines:
            info, workers[engine] = stack.enter_context(launch(pw, engine, paths))
            write(kind="start", seed=seed, engine=engine, info=info)
            print(engine, info["version"], flush=True)
        count = 0
        for block, order, tasks in blocks(seed, engines):
            for engine in order:
                run = workers[engine]
                for task in tasks:
                    url = site.install(task)
                    first = len(site.requests)
                    start = perf_counter_ns()
                    answer = run(task, url, start)
                    elapsed = perf_counter_ns() - start
                    requests = [r for r in site.requests[first:] if r != "/favicon.ico"]
                    count += len(requests)
                    write(kind="task", block=block, engine=engine, name=task.name, seed=task.seed,
                          elapsed_ns=elapsed, answer=answer, requests=requests)
                    if elapsed > TIMEOUT_MS * 1_000_000 or not task.correct(answer, requests):
                        raise ValueError(f"Failed {engine} {task.name} after {elapsed} ns: "
                                         f"{str(answer)[:160]}, {requests}")
            if block % 5 == 0:
                print(f"Seed {seed}, block {block}/{BLOCKS}", flush=True)
            if smoke:
                break
    # An optional browser favicon fetch may arrive even after page completion.
    icons = site.requests.count("/favicon.ico")
    if count + icons != len(site.requests):
        raise ValueError("Unattributed fixture requests")
    write(kind="stop", requests=count, favicons=icons)


def metrics(values):
    return {"median_ms": statistics.median(values) / 1e6,
            "p95_ms": sorted(values)[(95 * len(values) - 1) // 100] / 1e6}


def summarize(stream):
    events = iter(json.loads(line) for line in stream)
    header = next(events)
    if (header["workload"] != FROZEN_SHA256 or workload_digest() != FROZEN_SHA256
            or header["sources"] != source_hashes() or header["timeout_ms"] != TIMEOUT_MS):
        raise ValueError("Workload, harness or deadline changed")
    engines = {}
    times = defaultdict(list)
    groups = defaultdict(list)
    durations = defaultdict(list)
    trials = []
    for seed in SEEDS:
        for engine in ENGINES:
            start = next(events)
            info = start["info"]
            if start != dict(kind="start", seed=seed, engine=engine, info=info):
                raise ValueError("Unexpected worker or trial")
            if info != engines.setdefault(engine, info):
                raise ValueError(f"{engine} changed between trials")
        count = 0
        for block, order, tasks in blocks(seed, ENGINES):
            for engine in order:
                total = 0
                for task in tasks:
                    event = next(events)
                    ns = event["elapsed_ns"]
                    if ((event["kind"], event["block"], event["engine"], event["name"], event["seed"])
                            != ("task", block, engine, task.name, task.seed)
                            or type(ns) is not int or not 0 < ns <= TIMEOUT_MS * 1_000_000
                            or not task.correct(event["answer"], event["requests"])):
                        raise ValueError(f"Invalid {seed}/{block}/{engine}/{task.name}")
                    count += len(event["requests"])
                    if block:
                        times[engine].append(ns)
                        groups[engine, task.group].append(ns)
                        total += ns
                if block:
                    durations[engine].append(total)
        stop = next(events)
        if stop["kind"] != "stop" or stop["requests"] != count or stop["favicons"] < 0:
            raise ValueError("Invalid fixture request totals")
        trials.append(dict(seed=seed, requests=count, favicons=stop["favicons"],
                           median_block_ms={e: statistics.median(durations[e][-BLOCKS:]) / 1e6
                                            for e in ENGINES}))
    if next(events, None) is not None:
        raise ValueError("Extra observations")
    results = {
        e: dict(correct=len(times[e]), task=metrics(times[e]), block=metrics(durations[e]),
                groups={g: metrics(groups[e, g]) for g in GROUPS}) for e in ENGINES
    }
    return dict(host=header, browsers=engines, trials=trials, results=results,
                tasks_per_block=len(TASKS), measured_blocks=len(SEEDS) * BLOCKS)


def replay(folder):
    raw = folder / "raw.jsonl.gz"
    with gzip.open(raw, "rt", encoding="utf-8") as stream:
        report = summarize(stream)
    report["raw_sha256"] = digest(raw)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    for engine in ENGINES[:4]:
        parser.add_argument("--" + engine, type=Path)
    parser.add_argument("--smoke", nargs="+", choices=ENGINES, help="warm-up only, no report")
    args = parser.parse_args()
    if args.replay:
        report = replay(args.replay)
        if json.loads((args.replay / "report.json").read_bytes()) != report:
            raise ValueError("Report differs from replay")
        print("Verified answers, requests, order, timings, digests and report")
        return

    from playwright.sync_api import sync_playwright

    engines = args.smoke or ENGINES
    paths = {}
    for engine in set(engines).intersection(ENGINES[:4]):
        path = getattr(args, engine)
        if not path or not path.is_file():
            parser.error(f"Missing --{engine} executable")
        paths[engine] = path.resolve()
    if workload_digest() != FROZEN_SHA256:
        parser.error("The frozen workload changed")
    header = dict(recorded_utc=datetime.now(timezone.utc).isoformat(), os=platform.platform(),
                  cpu=platform.processor(), logical_cpus=os.cpu_count(), python=platform.python_version(),
                  playwright=importlib.metadata.version("playwright"), sources=source_hashes(),
                  workload=FROZEN_SHA256, timeout_ms=TIMEOUT_MS)
    args.out.mkdir(parents=True, exist_ok=False)
    with sync_playwright() as pw, gzip.open(args.out / "raw.jsonl.gz", "xt", encoding="utf-8",
                                           newline="\n", compresslevel=6) as stream:
        stream.write(json.dumps(header) + "\n")
        for seed in SEEDS:
            trial(pw, stream, seed, engines, paths, args.smoke)
            if args.smoke:
                return
    report = replay(args.out)
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8",
                                          newline="\n")
    for engine, row in report["results"].items():
        print(engine, row["correct"], row["block"])


if __name__ == "__main__":
    main()
