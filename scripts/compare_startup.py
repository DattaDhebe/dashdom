"""Compare ten simultaneous JavaScript opens on fresh Windows MCP workers.

Each pair alternates baseline/candidate order. The opening clock starts at
the ten-party HTTP barrier and stops after the tenth verified reply.
--smoke runs two validation pairs and permits one executable on both sides.
--dense adds 1,000 div/span pairs to every initial page. Specify it again
when replaying a dense recording. Leave TOKIO_WORKER_THREADS unset to record.
Replay requires only Python 3.11+ and the matching checkout. See
benchmarks/compat/STARTUP.md for the protocol and interpretation.
"""
import argparse
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import platform
import re
from socketserver import TCPServer
from statistics import median
import subprocess
import sys
from threading import Barrier, Thread
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "benchmarks/compat"), str(ROOT / "benchmarks")]
import sessions
from check_endurance import number, require, unique
from report import interval, percentile

SIDES = ("baseline", "candidate")
N = len(sessions.SESSIONS)
SEED = 202012
RAW = "opens.jsonl"
REPORT = "report.json"
SCHEMA = "dashdom-concurrent-opens-v1"
DENSE_SCHEMA = "dashdom-dense-opens-1000-v1"
MAX_PAIRS = 1000
MAX_LINE = 4096
MAX_COUNTER = 2**63 - 1
# These two complete recordings include their original source manifests.
# Both predate the stricter soak verifier, whose counter helpers we import.
ARCHIVED_RECORDINGS = {
    "90625828e214e1c1e4a608709a9f33687feb9682df9ba48c6f9923c358bb132b",  # v2.0.2
    "af35e088ed6c54a4a0b9b4bef7b5461015980f0d3243667edd436110569232a2",  # v2.1.0
}
METRICS = {
    "open_ms": ("open_ns", 1e6),
    "batch_ms": ("batch_ns", 1e6),
    "launch_to_open_ms": ("launch_to_open_ns", 1e6),
    "open_cpu_ms": ("open_cpu_ns", 1e6),
    "cpu_to_open_ms": ("cpu_to_open_ns", 1e6),
    "private_at_open_mib": ("private_at_open_bytes", 2**20),
    "private_change_mib": ("private_change_bytes", 2**20),
    "all_checks_ms": ("checks_ns", 1e6),
}


def check_hashes(hashes, smoke, pins=None):
    require(isinstance(hashes, dict) and set(hashes) == set(SIDES) and
            all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h) for h in hashes.values()),
            "Expected two lowercase SHA-256 digests")
    require(smoke or len(set(hashes.values())) == 2, "Identical binaries require --smoke")
    require(pins is None or pins == hashes, "Executable hashes differ from the supplied pins")


def local_path(path):
    # Reject UNC paths before resolving or inspecting a file.
    require(not str(path).replace("\\", "/").startswith("//"), "Use local files and directories")
    return path


def executable(path):
    candidate = local_path(path).resolve(strict=True)
    require(candidate.is_file() and candidate.suffix.lower() == ".exe", "Expected a Windows .exe file")
    with candidate.open("rb") as stream:
        require(stream.read(2) == b"MZ", "Missing Windows executable header")
    return candidate


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def sources():
    paths = ("scripts/compare_startup.py", "benchmarks/compat/sessions.py", "benchmarks/mcp_client.py",
             "benchmarks/report.py", "benchmarks/workload.py", "benchmarks/compat/check_endurance.py")
    return {p: sha256((ROOT / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for p in paths}


def snapshot(proc):
    cpu = proc.cpu_times()
    return dict(user_ns=round(cpu.user * 1e9), kernel_ns=round(cpu.system * 1e9),
                private_bytes=proc.memory_info().private)


class LoopbackSite(sessions.Site):
    def server_bind(self):
        # HTTPServer normally resolves the host name. The fixture needs only the numeric address.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


class DenseSite(LoopbackSite):
    # Build the additional markup once, outside the timed barrier.
    tiles = "".join(f'<div class="tile" data-index="{i}"><span></span></div>' for i in range(1000))
    guard = """
        if (document.querySelectorAll("div.tile > span").length !== 1000)
            throw new Error("incomplete tile list");
    """

    def fixture(self, path, cookie):
        reply = super().fixture(path, cookie)
        if reply is None or not path.startswith("/open/"):
            return reply
        header, page = reply
        # If the count is wrong, the script cannot set storage or register
        # the click handler. Both effects are required by sessions.verify.
        require(page.count("<script>") == 1, "Unexpected initial session script")
        return header, self.tiles + page.replace("<script>", "<script>" + self.guard, 1)


class OpenChecks(dict):
    """Observe the original verifier's successful counter increments only."""
    def __init__(self, process, record):
        super().__init__(dict.fromkeys(sessions.PHASES, 0))
        self.process = process
        self.record = record
        self.stamps = []

    def release(self):
        # Barrier.action executes with all ten request handlers still waiting.
        self.record["at_barrier"] = snapshot(self.process)
        self.released = perf_counter_ns()

    def __setitem__(self, phase, count):
        super().__setitem__(phase, count)
        if phase != "open":
            return
        now = perf_counter_ns()
        self.stamps.append(now - self.released)
        if count == N:
            self.record["after_open"] = snapshot(self.process)
            self.record.update(verified_open_ns=self.stamps, dispatch_to_barrier_ns=self.released - self.dispatch)


def run(path, expected, psutil, *, dense=False):
    require(digest(path) == expected, "Executable changed before launch")
    row = dict(status="failed", phase="start", clean_exit=False, started_utc=datetime.now(timezone.utc).isoformat(),
               executable_sha256=expected, sessions=N, processes=1, origin="loopback")
    try:
        site_type = DenseSite if dense else LoopbackSite
        with site_type() as site:
            require(site.server_address[0] == "127.0.0.1", "Expected the loopback fixture")
            thread = Thread(target=site.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            try:
                worker = sessions.Worker("dashdom", path, subprocess.DEVNULL)
                try:
                    worker.deadline = perf_counter_ns() + 60_000_000_000
                    row["version"] = worker.handshake()["server"]["version"]
                    checks = OpenChecks(psutil.Process(worker.proc.pid), row)
                    row["checks"] = checks
                    site.barrier = Barrier(N, action=checks.release, timeout=10)
                    checks.dispatch = perf_counter_ns()
                    row["launch_to_dispatch_ns"] = checks.dispatch - worker.started
                    sessions.verify(worker, site, row)
                    row["checks_ns"] = perf_counter_ns() - checks.dispatch
                finally:
                    site.barrier.abort()
                    row["clean_exit"] = worker.close()
            finally:
                site.shutdown()
                thread.join()
                row.update(peak_pending_initial_requests=site.peak, requests=site.requests,
                           verified_requests=len(site.seen))
        if not row["clean_exit"]:
            row["phase"] = "shutdown"
            raise RuntimeError("Unclean worker shutdown")
        row.update(status="passed", phase="complete")
    except Exception as error:
        row["reason"] = type(error).__name__
    if "checks" in row:
        row["checks"] = dict(row["checks"])
    return row


def order(index):
    return SIDES if index % 2 == 0 else SIDES[::-1]


def collect(folder, paths, pairs, smoke, pins, *, dense=False):
    require(sys.platform == "win32", "Recording requires Windows")
    require("TOKIO_WORKER_THREADS" not in os.environ,
            "Unset TOKIO_WORKER_THREADS to measure each executable's default worker pool")
    hashes = {side: digest(path) for side, path in paths.items()}
    check_hashes(hashes, smoke, pins)
    try:
        import psutil
    except ImportError as exc:
        raise ValueError("Recording requires psutil. Install it with python -m pip install psutil") from exc
    header = dict(schema=DENSE_SCHEMA if dense else SCHEMA, mode="smoke" if smoke else "paired",
                  pairs=pairs, hashes=hashes,
                  sources=sources(), system=platform.system(), architecture=platform.machine(),
                  python=platform.python_version(), psutil=psutil.__version__,
                  started_utc=datetime.now(timezone.utc).isoformat())
    folder.mkdir(parents=True, exist_ok=False)
    with (folder / RAW).open("x", encoding="utf-8", newline="\n") as stream:
        def emit(record):
            print(json.dumps(record, separators=(",", ":")), file=stream, flush=True)
        emit(header)
        for i in range(pairs):
            for side in order(i):
                row = run(paths[side], hashes[side], psutil, dense=dense)
                emit(dict(pair=i + 1, side=side, **row))
                if row["status"] != "passed":
                    return  # Keep the failing attempt. No retries or partial comparison.
            print(f"Verified pair {i + 1}/{pairs}", file=sys.stderr, flush=True)
        require(hashes == {s: digest(p) for s, p in paths.items()}, "Executable changed")
        emit(dict(finished_utc=datetime.now(timezone.utc).isoformat(), workers=2 * pairs))


def observations(row):
    require(set(row) == {"pair", "side", "status", "phase", "clean_exit", "started_utc", "executable_sha256",
                         "sessions", "processes", "origin", "version", "checks", "launch_to_dispatch_ns",
                         "at_barrier", "after_open", "verified_open_ns", "dispatch_to_barrier_ns",
                         "checks_ns", "peak_pending_initial_requests", "requests", "verified_requests"},
            "Unexpected worker record fields")
    for key in ("sessions", "processes", "peak_pending_initial_requests", "requests", "verified_requests"):
        number(row[key], 1, 3 * N)
    require(isinstance(row["checks"], dict) and all(type(v) is int for v in row["checks"].values()),
            "Invalid phase counts")
    require(row["phase"] == "complete" and row["status"] == "passed" and row["clean_exit"] is True
            and row["checks"] == dict.fromkeys(sessions.PHASES, N)
            and row["sessions"] == row["peak_pending_initial_requests"] == N
            and row["requests"] == row["verified_requests"] == 3 * N and row["origin"] == "loopback"
            and row["processes"] == 1,
            "Expected all 60 checks, 30 verified requests, 10 concurrent opens and clean exit")
    stamps = row["verified_open_ns"]
    require(isinstance(stamps, list) and len(stamps) == N
            and all(type(n) is int and 0 < n <= MAX_COUNTER for n in stamps)
            and stamps == sorted(stamps), "Invalid reply timings")
    prep, barrier, elapsed = (row[k] for k in ("launch_to_dispatch_ns", "dispatch_to_barrier_ns", "checks_ns"))
    require(all(type(ns) is int and 0 < ns <= MAX_COUNTER for ns in (prep, barrier, elapsed))
            and elapsed > barrier + stamps[-1], "Invalid phase clocks")
    before, after = row["at_barrier"], row["after_open"]
    for record in (before, after):
        require(isinstance(record, dict) and set(record) == {"user_ns", "kernel_ns", "private_bytes"}
                and all(type(v) is int and 0 <= v <= MAX_COUNTER for v in record.values())
                and record["private_bytes"] > 0,
                "Invalid resource snapshot")
    keys = ("user_ns", "kernel_ns")
    require(all(after[k] >= before[k] for k in keys), "CPU counters decreased")
    return dict(open_ns=stamps[-1], batch_ns=barrier + stamps[-1],
                launch_to_open_ns=prep + barrier + stamps[-1], checks_ns=elapsed,
                open_cpu_ns=sum(after[k] - before[k] for k in keys),
                cpu_to_open_ns=sum(after[k] for k in keys), private_at_open_bytes=after["private_bytes"],
                private_change_bytes=after["private_bytes"] - before["private_bytes"])


def compare(samples, smoke):
    result = {}
    for name, (field, unit) in METRICS.items():
        a, b = ([row[field] / unit for row in samples[s]] for s in SIDES)
        delta = [x - y for x, y in zip(a, b, strict=True)]
        item = dict(baseline_median=median(a), candidate_median=median(b),
                    baseline_p95=percentile(a, .95), candidate_p95=percentile(b, .95),
                    median_saved=median(delta), candidate_lower=sum(x > 0 for x in delta))
        if not smoke:
            item["bootstrap_95_saved"] = interval(delta, SEED)
        if field in ("open_ns", "batch_ns", "launch_to_open_ns", "checks_ns"):
            ratios = [x / y for x, y in zip(a, b, strict=True)]
            item.update(median_speedup=median(ratios),
                        baseline_first_speedup=median(ratios[::2]), candidate_first_speedup=median(ratios[1::2]))
            if not smoke:
                item["bootstrap_95_speedup"] = interval(ratios, SEED)
        result[name] = item
    return result


def decode(raw):
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(isinstance(record, dict), "Expected a JSON object")
    return record


def read(path, limit):
    require(path.is_file() and not path.is_symlink(), f"Missing or redirected input {path.name}")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(0 < len(raw) <= limit, f"Empty or oversized input {path.name}")
    return raw


def stamp(value):
    require(isinstance(value, str), "Missing UTC timestamp")
    item = datetime.fromisoformat(value)
    require(item.tzinfo == timezone.utc, "Expected UTC timestamps")
    return item


def replay(folder, pins=None, *, dense=False):
    raw = read(local_path(folder) / RAW, (2 * MAX_PAIRS + 2) * MAX_LINE)
    lines = raw.splitlines()
    require(2 <= len(lines) <= 2 * MAX_PAIRS + 2 and all(0 < len(line) <= MAX_LINE for line in lines),
            "Invalid number or size of observation records")
    data = [decode(line) for line in lines]
    header = data[0]
    require(set(header) == {"schema", "mode", "pairs", "hashes", "sources", "system", "architecture",
                            "python", "psutil", "started_utc"}, "Unexpected metadata fields")
    digests, count = header["hashes"], header["pairs"]
    raw_sha256 = sha256(raw).hexdigest()
    require(header["schema"] == (DENSE_SCHEMA if dense else SCHEMA),
            "Wrong startup workload. Use --dense only for dense recordings")
    require(header["sources"] == sources() or (not dense and raw_sha256 in ARCHIVED_RECORDINGS),
            "Changed harness")
    require(header["system"] == "Windows"
            and all(isinstance(header[k], str) and re.fullmatch(r"[a-zA-Z0-9_.+-]{1,64}", header[k])
                    for k in ("python", "psutil", "architecture"))
            and N == 10 and len(sessions.PHASES) == 6, "Changed harness or host")
    smoke = header["mode"] == "smoke"
    require(type(count) is int and 2 <= count <= MAX_PAIRS and count % 2 == 0
            and ((smoke and count == 2) or header["mode"] == "paired"), "Invalid mode or pair count")
    check_hashes(digests, smoke, pins)
    require(len(data) == 2 * count + 2, "Incomplete trial. Inspect opens.jsonl for the failed attempt")
    last = stamp(header["started_utc"])
    samples = {s: [] for s in SIDES}
    versions = {}
    records = iter(data[1:])
    for i in range(count):
        for side in order(i):
            row = next(records)
            require(number(row["pair"], 1, count) == i + 1 and row["side"] == side
                    and row["executable_sha256"] == digests[side],
                    "Invalid pair order or executable identity")
            require(isinstance(row["version"], str)
                    and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.+-]{1,48})?", row["version"])
                    and versions.setdefault(side, row["version"]) == row["version"], "Unexpected MCP version")
            started = stamp(row["started_utc"])
            require(started >= last, "Out-of-order worker timestamps")
            last = started
            samples[side].append(observations(row))
    end = next(records)
    require(set(end) == {"workers", "finished_utc"} and type(end["workers"]) is int
            and end["workers"] == 2 * count and stamp(end["finished_utc"]) > last,
            "Invalid or missing completion record")
    return dict(run=header, raw_sha256=raw_sha256, status="passed",
                finished_utc=end["finished_utc"], versions=versions,
                per_build=dict(workers=count, completed_checks=60 * count, verified_requests=30 * count),
                metrics=compare(samples, smoke))


def check_saved(folder, pins=None, *, dense=False):
    report = replay(folder, pins, dense=dense)
    saved = decode(read(folder / REPORT, 1 << 20))
    # Compare JSON types too. In Python, True == 1 and 1.0 == 1.
    require(json.dumps(saved, sort_keys=True, allow_nan=False) == json.dumps(report, sort_keys=True),
            "Saved report differs from replay")
    return report


def display(report):
    info = report["per_build"]
    if report["run"]["schema"] == DENSE_SCHEMA:
        print("Dense workload with 1,000 div/span pairs on each initial page")
    print(f'{info["workers"]} pairs | per build {info["completed_checks"]} checks and '
          f'{info["verified_requests"]} verified requests | all passed')
    if report["run"]["mode"] == "smoke":
        print("Smoke validation only. No performance inference.")
    for side in SIDES:
        print(side, report["versions"][side], report["run"]["hashes"][side])
    print("Metric                  baseline  candidate   saved    paired 95% interval for savings")
    for label, entry in report["metrics"].items():
        bounds = entry.get("bootstrap_95_saved")
        ci = f"[{bounds[0]:.3f}, {bounds[1]:.3f}]" if bounds else ""
        print(f'{label:23} {entry["baseline_median"]:8.3f} {entry["candidate_median"]:10.3f} '
              f'{entry["median_saved"]:8.3f}    {ci}')
    focus = report["metrics"]["open_ms"]
    if "bootstrap_95_speedup" in focus:
        lo, hi = focus["bootstrap_95_speedup"]
        print(f'Open median paired speedup {focus["median_speedup"]:.3f}x [{lo:.3f}, {hi:.3f}]')
        print(f'Open ratio by launch order | baseline first {focus["baseline_first_speedup"]:.3f}x '
              f'| candidate first {focus["candidate_first_speedup"]:.3f}x')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--dense", action="store_true", help="Record or replay the dense page workload")
    length = parser.add_mutually_exclusive_group()
    length.add_argument("--pairs", type=int, help="Even number of pairs, default 20")
    length.add_argument("--smoke", action="store_true")
    for side in SIDES:
        parser.add_argument("--" + side, type=Path, help="Path to a trusted Windows executable for recording")
        parser.add_argument("--" + side + "-sha256", help="Optional trusted digest for recording or replay")
    args = parser.parse_args(argv)
    try:
        pins = {s: getattr(args, s + "_sha256") for s in SIDES if getattr(args, s + "_sha256") is not None}
        if pins:
            check_hashes(pins, args.smoke or bool(args.replay))
        if args.out:
            require(args.baseline and args.candidate, "Supply --baseline and --candidate executable paths")
            folder = local_path(args.out)
            require(not folder.exists() and not folder.is_symlink(), "Use a new --out directory")
            pairs = 2 if args.smoke else 20 if args.pairs is None else args.pairs
            require(2 <= pairs <= MAX_PAIRS and not pairs % 2, f"Use an even pair count from 2 to {MAX_PAIRS}")
            paths = {s: executable(getattr(args, s)) for s in SIDES}
            collect(folder, paths, pairs, args.smoke, pins or None, dense=args.dense)
            report = replay(folder, pins or None, dense=args.dense)
            with (folder / REPORT).open("x", encoding="utf-8", newline="\n") as out:
                json.dump(report, out, indent=2, allow_nan=False)
                out.write("\n")
        else:
            require(not (args.baseline or args.candidate or args.smoke or args.pairs is not None),
                    "Replay accepts only the output directory, optional --dense and digest pins")
            report = check_saved(args.replay, pins or None, dense=args.dense)
        display(report)
    except (KeyError, TypeError, ValueError, OSError, OverflowError, RecursionError) as exc:
        parser.error(f"Cannot verify startup comparison ({type(exc).__name__}) {exc}")


if __name__ == "__main__":
    main()
