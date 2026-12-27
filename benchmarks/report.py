"""Re-check the schedule, answers and actions against a saved JSONL run."""

from collections import Counter
from pathlib import Path
from statistics import median
import json
import math
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_client import LP_SHA256, PROTOCOL, TIMEOUT_MS
from workload import BLOCKS, ENGINES, FROZEN_SHA256, GROUPS, SEEDS, case, schedule, workload_digest


def percentile(values, p):
    return sorted(values)[math.ceil(len(values) * p) - 1]


def interval(ratios, seed):
    rng = random.Random(seed)
    medians = [median(rng.choices(ratios, k=len(ratios))) for _ in range(10_000)]
    return [percentile(medians, p) for p in (0.025, 0.975)]


def required_calls(task, engine):
    if engine == "lightpanda":
        return ["evaluate" if task.group in ("documents", "extraction") else "run"]
    calls = ["dashdom_navigate"]
    if task.group == "extraction":
        calls.append("dashdom_extract")
    calls.extend(["dashdom_fill"] * len(task.fields))
    calls.extend(["dashdom_click"] * (task.clicks or int(bool(task.fields))))
    return calls


def valid(row):
    task = case(row["name"], row["seed"])
    calls = required_calls(task, row["engine"])
    can_wait = row["engine"] == "dashdom" and task.group in ("forms", "dynamic")
    return (not row["error"] and not row["timeout"]
            and 0 < row["elapsed_ns"] <= TIMEOUT_MS * 1_000_000
            and (row["calls"] == calls or (can_wait and row["calls"] == calls + ["dashdom_wait"]))
            and row["response_bytes"] > 0 and task.correct(row["answer"], row["requests"]))


def metrics(rows):
    elapsed = [r["elapsed_ns"] for r in rows]
    successes = sum(valid(r) for r in rows)
    size = sum(r["response_bytes"] for r in rows)
    return dict(samples=len(rows), successes=successes, success_rate=successes / len(rows),
                timeouts=sum(r["timeout"] for r in rows), retries=0,
                median_ms=median(elapsed) / 1e6, p95_ms=percentile(elapsed, 0.95) / 1e6,
                success_per_second=successes * 1e9 / sum(elapsed),
                response_bytes=size, estimated_tokens=math.ceil(size / 4),
                cpu_s=sum(r["cpu_s"] for r in rows) if all(r["cpu_s"] is not None for r in rows) else None,
                peak_kib=max((r["peak_kib"] for r in rows if r["peak_kib"]), default=None))


def trial_report(rows, seed):
    by_engine = {name: [r for r in rows if r["engine"] == name and r["block"] > 0] for name in ENGINES}
    groups = {}
    for group, tasks in GROUPS.items():
        groups[group] = {name: metrics([r for r in batch if r["name"] in tasks])
                         for name, batch in by_engine.items()}
    # Compare integer nanoseconds so the exact 5% boundary stays inclusive.
    guards = {g: round(m["dashdom"]["p95_ms"] * 1e6) * 100
              <= round(m["lightpanda"]["p95_ms"] * 1e6) * 105 for g, m in groups.items()}
    ratios = []
    for block in range(1, BLOCKS + 1):
        dash, lp = (sum(r["elapsed_ns"] for r in by_engine[name] if r["block"] == block)
                    for name in ENGINES)
        ratios.append(dash / lp)
    bootstrap_seed = seed + 1
    ci = interval(ratios, bootstrap_seed)
    correct = all(valid(r) for r in rows)
    return dict(seed=seed, bootstrap_seed=bootstrap_seed, resamples=10_000,
                totals={name: metrics(batch) for name, batch in by_engine.items()},
                groups=groups, p95_checks=guards, paired_block_ratios=ratios,
                median_ratio=median(ratios), ci95=ci, correct=correct,
                passed=correct and ci[1] <= 0.80 and all(guards.values()))


def analyze(events):
    if not events or events[0]["kind"] != "meta" or events[-1]["kind"] != "complete":
        raise ValueError("missing run header or completion marker")
    meta = events[0]
    if (meta["mode"] not in ("smoke", "compare") or tuple(meta["seeds"]) != SEEDS
            or meta["cache"] != "no-store" or meta["retries"] or meta["timeout_ms"] != TIMEOUT_MS):
        raise ValueError("run parameters differ from the frozen protocol")
    if meta["workload"] != FROZEN_SHA256 or workload_digest() != FROZEN_SHA256:
        raise ValueError("unexpected workload revision")
    compare = meta["mode"] == "compare"
    allowed = {"start", "sample", "stop"}
    if compare:
        allowed.update(("parallel", "wall"))
    if any(e["kind"] not in allowed for e in events[1:-1]):
        raise ValueError("unexpected event in run")
    engines = tuple(meta["binaries"])
    if engines not in (("dashdom",), ENGINES):
        raise ValueError("unexpected engine list")
    if compare and (engines != ENGINES or meta["system"] != "Linux" or meta["arch"] != "x86_64"
                    or meta["binaries"]["lightpanda"]["sha256"] != LP_SHA256
                    or any(meta["limits"].get(k, "max").startswith("max") for k in ("cpu.max", "memory.max"))):
        raise ValueError("invalid comparison environment")
    samples = [e for e in events if e["kind"] == "sample"]
    parallel = [e for e in events if e["kind"] == "parallel"]
    if len(parallel) != (len(ENGINES) * 2 * 2 * sum(map(len, GROUPS.values())) if compare else 0):
        raise ValueError("unexpected parallel sample count")
    if sum(e["kind"] == "wall" for e in events) != (len(ENGINES) * 2 if compare else 0):
        raise ValueError("unexpected parallel timing count")
    for r in samples + parallel:
        if type(r["elapsed_ns"]) is not int or r["elapsed_ns"] <= 0:
            raise ValueError("invalid elapsed time")
        if r["cpu_s"] is not None and (not math.isfinite(r["cpu_s"]) or r["cpu_s"] < 0):
            raise ValueError("invalid CPU time")
        if r["peak_kib"] is not None and (type(r["peak_kib"]) is not int or r["peak_kib"] <= 0):
            raise ValueError("invalid peak memory")
    expected = [(trial, block, name, t.name, t.seed)
                for trial, seed in enumerate(SEEDS, 1)
                for block, order, batch in schedule(seed)
                if compare or (trial == 1 and block == 0)
                for name in order if name in engines for t in batch]
    if [(r["trial"], r["block"], r["engine"], r["name"], r["seed"]) for r in samples] != expected:
        raise ValueError("missing, duplicated or misordered sample")
    expected_workers = [(i, name, 0) for i in ([1, 2] if compare else [1]) for name in engines]
    if compare:
        expected_workers.extend(("parallel", name, slot) for name in engines for slot in range(2))
    for kind in ("start", "stop"):
        if Counter((r["trial"], r["engine"], r["slot"]) for r in events if r["kind"] == kind) != Counter(expected_workers):
            raise ValueError(f"unexpected worker {kind} count")
    if any(e["protocol"] != PROTOCOL or e["cold_ns"] <= 0 for e in events if e["kind"] == "start"):
        raise ValueError("invalid worker negotiation or cold start")
    failures = [dict(engine=r["engine"], name=r["name"], seed=r["seed"], error=r["error"] or "verification")
                for r in samples + parallel if not valid(r)]
    clean = all(e["clean"] for e in events if e["kind"] == "stop")
    result = dict(accepted=False, correct=not failures and clean, failures=failures, clean=clean,
                  cold=[e for e in events if e["kind"] == "start"])
    if not compare:
        result["smoke"] = {engine: metrics([r for r in samples if r["engine"] == engine]) for engine in engines}
        return result
    result["missing_usage"] = any(r["peak_kib"] is None or r["cpu_s"] is None for r in samples + parallel)
    result["parallel_success_per_second"] = {}
    for engine in engines:
        for phase, seed in zip(("warm", "measured"), SEEDS):
            tasks = next(schedule(seed))[2]
            rows = [r for r in parallel if r["engine"] == engine and r["phase"] == phase]
            if [(r["slot"], r["name"], r["seed"]) for r in rows] != [
                (i, t.name, t.seed) for i in range(2) for t in tasks
            ]:
                raise ValueError("incomplete parallel sample")
            wall, = [e["elapsed_ns"] for e in events if e["kind"] == "wall"
                     and e["engine"] == engine and e["phase"] == phase]
            if type(wall) is not int or wall <= 0:
                raise ValueError("invalid parallel wall time")
            if phase == "measured":
                result["parallel_success_per_second"][engine] = sum(valid(r) for r in rows) * 1e9 / wall
    trials = [trial_report([r for r in samples if r["trial"] == i], seed)
              for i, seed in enumerate(SEEDS, 1)]
    result.update(trials=trials, accepted=result["correct"] and not result["missing_usage"]
                  and all(t["passed"] for t in trials))
    return result


def summarize(out):
    events = [json.loads(line) for line in (out / "raw.jsonl").read_text(encoding="utf-8").splitlines()]
    report = analyze(events)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(summarize(Path(sys.argv[1])), indent=2))
