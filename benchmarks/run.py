"""Run from the repository root. No package installation required."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import perf_counter_ns
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_client import LIGHTPANDA, LP_SHA256, TIMEOUT_MS, Worker
from report import summarize
from workload import ENGINES, FROZEN_SHA256, SEEDS, Site, schedule, workload_digest


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def command(*args):
    try:
        return subprocess.check_output(args, stderr=subprocess.DEVNULL, text=True, timeout=10).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def metadata(paths, mode):
    if workload_digest() != FROZEN_SHA256:
        raise SystemExit("generated tasks differ from the frozen v1 workload")
    binaries = {name: {"file": str(path), "sha256": sha(path)} for name, path in paths.items()}
    if "lightpanda" in paths and binaries["lightpanda"]["sha256"] != LP_SHA256:
        raise SystemExit(f"expected official Lightpanda {LIGHTPANDA} x86_64 Linux release")
    for name, path in paths.items():
        binaries[name]["version"] = command(path, "version" if name == "lightpanda" else "--version")
    system = platform.system()
    limits, model = {}, platform.processor()
    if system == "Linux":
        model = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                      if s.startswith("model name")), model)
        group = Path("/sys/fs/cgroup")
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::"):
                group /= line[3:].lstrip("/")
        for name in ("memory.max", "cpu.max"):
            if (group / name).is_file():
                limits[name] = (group / name).read_text().strip()
        limits["affinity"] = sorted(os.sched_getaffinity(0))
    if mode == "compare":
        if system != "Linux" or platform.machine() != "x86_64":
            raise SystemExit("comparison requires Linux x86_64")
        if any(limits.get(key, "max").startswith("max") for key in ("memory.max", "cpu.max")):
            raise SystemExit("use a cgroup v2 with finite CPU and memory limits. See docs/BENCHMARKS.md")
        if paths["dashdom"] != Path("target/release/dashdom").resolve():
            raise SystemExit("compare expects the optimized binary at target/release/dashdom")
    return dict(mode=mode, argv=sys.argv, system=system, platform=platform.platform(),
                arch=platform.machine(), cpu=model, cpu_count=os.cpu_count(), limits=limits,
                python=sys.version, rustc=command("rustc", "-Vv"), binaries=binaries,
                commit=command("git", "rev-parse", "HEAD"), cargo_lock=sha(Path("Cargo.lock")),
                sources={p.as_posix(): sha(p) for p in [Path("Cargo.toml"), *Path("src").rglob("*")] if p.is_file()},
                harness={p.name: sha(p) for p in Path(__file__).parent.glob("*.py")},
                workload=FROZEN_SHA256, seeds=SEEDS, timeout_ms=TIMEOUT_MS, retries=0, cache="no-store")


@contextmanager
def worker(out, log, engine, path, trial, slot):
    with (out / f"{trial}-{engine}-{slot}.stderr").open("xb") as err:
        process = Worker(engine, path, err)
        try:
            log("start", trial=trial, engine=engine, slot=slot, **process.handshake())
            yield process
        finally:
            log("stop", trial=trial, engine=engine, slot=slot, clean=process.close())


def primary(out, paths, log, smoke):
    for trial, seed in enumerate(SEEDS, 1):
        with Site() as site, ExitStack() as stack:
            workers = {name: stack.enter_context(worker(out, log, name, path, trial, 0))
                       for name, path in paths.items()}
            requests = 0
            for block, order, tasks in schedule(seed):
                for name in order:
                    if name in workers:
                        for task in tasks:
                            sample = workers[name].measure(task, site)
                            log("sample", trial=trial, block=block, **sample)
                            requests += len(sample["requests"])
                if smoke:
                    break
        if requests != len(site.requests):
            raise RuntimeError("unattributed requests between or after tasks")
        if smoke:
            break


def parallel(out, paths, log):
    """Separate two-worker throughput sample. Both workers run a full warm-up."""
    _, _, warm = next(schedule(SEEDS[0]))
    _, _, measured = next(schedule(SEEDS[1]))
    for name, path in paths.items():
        with ExitStack() as stack:
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=2))
            sites = [stack.enter_context(Site()) for _ in range(2)]
            workers = [stack.enter_context(worker(out, log, name, path, "parallel", i)) for i in range(2)]

            def run(i, tasks):
                return [workers[i].measure(task, sites[i]) for task in tasks]

            counts = [0, 0]
            for phase, tasks in (("warm", warm), ("measured", measured)):
                start = perf_counter_ns()
                jobs = [pool.submit(run, i, tasks) for i in range(2)]
                batches = [job.result() for job in jobs]
                elapsed = perf_counter_ns() - start
                for slot, batch in enumerate(batches):
                    for sample in batch:
                        log("parallel", phase=phase, slot=slot, **sample)
                        counts[slot] += len(sample["requests"])
                log("wall", engine=name, phase=phase, elapsed_ns=elapsed)
        if counts != [len(site.requests) for site in sites]:
            raise RuntimeError("unattributed requests in parallel run")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("smoke", "compare"))
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--lightpanda", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "compare" and not args.lightpanda:
        parser.error("compare requires --lightpanda")
    os.environ["LIGHTPANDA_DISABLE_TELEMETRY"] = "true"
    paths = {name: getattr(args, name).resolve() for name in ENGINES if getattr(args, name)}
    meta = metadata(paths, args.mode)
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / "raw.jsonl").open("x", encoding="utf-8") as raw:
        def log(kind, **fields):
            print(json.dumps(dict(kind=kind, **fields)), file=raw, flush=True)

        log("meta", **meta)
        try:
            primary(args.out, paths, log, args.mode == "smoke")
            if args.mode == "compare":
                parallel(args.out, paths, log)
            log("complete")
        except BaseException as exc:
            log("abort", error=repr(exc))
            raise
    report = summarize(args.out)
    print(json.dumps(report, indent=2))
    if not report["correct"] or (args.mode == "compare" and not report["accepted"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
