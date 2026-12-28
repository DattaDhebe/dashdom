"""Sample Windows browser private commit at task boundaries, outside timing trials."""

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_bench import ROOT, SEEDS, TIMEOUT_MS, Site, digest, launch, schedule, source_hashes

TIMING = ROOT / "docs/results/desktop-windows/report.json"
ENGINES = ("dashdom", "chrome")


def harness():
    return {**source_hashes(), "scripts/browser_memory.py":
            hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()}


def sample(root):
    """Read each live process once. A renderer can exit during enumeration."""
    import psutil

    sizes = [root.memory_info().private]
    exited = 0
    for child in root.children(recursive=True):
        try:
            sizes.append(child.memory_info().private)
        except psutil.NoSuchProcess:
            exited += 1
    return sizes, exited


def measure(pw, engine, path, seed, expected, record):
    import psutil

    # Only one browser is open. Locate its root among the newly launched
    # children of this Python process or the Playwright driver.
    driver = psutil.Process()
    before = {driver, *driver.children(recursive=True)}
    requests = 0
    with Site() as site, launch(pw, engine, {engine: path}) as (info, run):
        if info != expected:
            raise ValueError(f"{engine} differs from the timing run")
        root, = [p for p in driver.children(recursive=True)
                 if p not in before and p.parent() in before
                 and Path(p.exe()).samefile(path)]
        record(kind="start", engine=engine, seed=seed, browser=info)
        for block, _, tasks in schedule(seed):
            for task in tasks:
                url = site.install(task)
                first = len(site.requests)
                start = perf_counter_ns()
                answer = run(task, url, start)
                elapsed = perf_counter_ns() - start
                sizes, exited = sample(root)
                paths = [p for p in site.requests[first:] if p != "/favicon.ico"]
                requests += len(paths)
                if not task.correct(answer, paths) or elapsed > TIMEOUT_MS * 1_000_000:
                    raise ValueError(f"Failed {engine} {task.name} in block {block}")
                record(kind="sample", name=task.name, seed=task.seed, block=block, answer=answer,
                       requests=paths, private_bytes=sizes, exited=exited, elapsed_ns=elapsed)
            if block % 10 == 0:
                print(engine, seed, block, "sampled", len(sizes), "processes", flush=True)
    icons = site.requests.count("/favicon.ico")
    if requests + icons != len(site.requests):
        raise ValueError("Unexpected fixture requests")
    record(kind="stop", requests=requests, favicons=icons)


def replay_memory(folder):
    timing = json.loads(TIMING.read_bytes())
    raw = folder / "samples.jsonl.gz"
    with gzip.open(raw, "rt", encoding="utf-8") as stream:
        events = iter(map(json.loads, stream))
        header = next(events)
        if header["sources"] != harness() or header["os"] != timing["host"]["os"]:
            raise ValueError("Unexpected measurement environment")
        trials = []
        for i, seed in enumerate(SEEDS):
            totals = {}
            for engine in (ENGINES if i == 0 else ENGINES[::-1]):
                if next(events) != dict(kind="start", seed=seed, engine=engine,
                                        browser=timing["browsers"][engine]):
                    raise ValueError("Browser identity or order changed")
                sizes, processes = [], []
                requests = exited = 0
                for block, _, tasks in schedule(seed):
                    for task in tasks:
                        row = next(events)
                        parts = row["private_bytes"]
                        if ((row["kind"], row["block"], row["name"], row["seed"])
                                != ("sample", block, task.name, task.seed)
                                or not task.correct(row["answer"], row["requests"])
                                or not 0 < row["elapsed_ns"] <= TIMEOUT_MS * 1_000_000
                                or len(parts) < (2 if engine == "chrome" else 1)
                                or any(type(n) is not int or n <= 0 for n in parts)):
                            raise ValueError(f"Invalid sample for {engine} {task.name}")
                        requests += len(row["requests"])
                        if block:
                            sizes.append(sum(parts))
                            processes.append(len(parts))
                            exited += row["exited"]
                stop = next(events)
                if stop["kind"] != "stop" or stop["requests"] != requests:
                    raise ValueError("Incomplete request accounting")
                totals[engine] = dict(samples=len(sizes), peak_private_bytes=max(sizes),
                                      min_processes=min(processes), max_processes=max(processes),
                                      exited_during_sampling=exited)
            trials.append(totals)
        if next(events, None) is not None:
            raise ValueError("Extra measurements")
    peaks = {key: max(t[key]["peak_private_bytes"] for t in trials) for key in ENGINES}
    return dict(host=header, trials=trials, peak_private_bytes=peaks, raw_sha256=digest(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Private commit measurement requires Windows")
    import psutil
    from playwright.sync_api import sync_playwright

    timing = json.loads(TIMING.read_bytes())
    args.out.mkdir(parents=True, exist_ok=False)
    with sync_playwright() as pw, gzip.open(args.out / "samples.jsonl.gz", "xt", encoding="utf-8",
                                           newline="\n") as stream:
        def record(**event):
            stream.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")

        record(os=platform.platform(), recorded_utc=datetime.now(timezone.utc).isoformat(),
               psutil=psutil.__version__, sources=harness())
        for i, seed in enumerate(SEEDS):
            for key in (ENGINES if i == 0 else ENGINES[::-1]):
                measure(pw, key, getattr(args, key).resolve(), seed, timing["browsers"][key], record)
    report = replay_memory(args.out)
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n",
                                          encoding="utf-8", newline="\n")
    print(report["peak_private_bytes"])


if __name__ == "__main__":
    main()
