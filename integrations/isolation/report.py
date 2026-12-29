"""Report one native worker's startup policy and resource use without loading a page."""

import argparse
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
from isolated_worker import Worker
from serve import read_catalog
from worker_budget import add_budget_arguments, resolve_budget

MAX_BYTES = 2048
HOSTS = {"linux": "linux", "win32": "windows", "darwin": "macos"}
MODES = {"windows-job": "win32", "linux-sandbox": "linux", "isolated-reads": "linux", "macos-limits": "darwin"}


def require(condition):
    if not condition:
        raise ValueError("Worker report check failed")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default errors may quote an input path or an unknown option.
        raise ValueError("Invalid report arguments")


def options(argv):
    parser = Parser(prog="report.py", description=__doc__, allow_abbrev=False)
    parser.add_argument("--dashdom", type=Path, required=True, help="Trusted native DashDOM executable")
    group = parser.add_mutually_exclusive_group()
    for mode in MODES:
        group.add_argument("--" + mode, action="store_const", const=mode, dest="mode")
    add_budget_arguments(parser)
    parser.set_defaults(mode="native")
    return parser.parse_args(argv)


def architecture():
    if sys.platform == "win32":
        import sysconfig
        arch = sysconfig.get_platform()
    else:
        arch = os.uname().machine
    return {"win-amd64": "x64", "win-arm64": "arm64", "x86_64": "x64",
            "aarch64": "arm64", "arm64": "arm64"}.get(arch, "other")


def windows_policy(worker, budget):
    from windows_job import FLAGS
    job = worker._job
    require(job is not None and job.contains(worker._proc))
    limits = job.limits()
    basic = limits.BasicLimitInformation
    require(basic.LimitFlags & FLAGS == FLAGS and basic.ActiveProcessLimit == 1
            and basic.PerProcessUserTimeLimit == budget.cpu_seconds * 10_000_000
            and limits.ProcessMemoryLimit == budget.memory_bytes)
    return dict(job_member=True, kill_on_job_close=True,
                active_processes_max=basic.ActiveProcessLimit,
                user_cpu_seconds=basic.PerProcessUserTimeLimit // 10_000_000,
                process_commit_bytes=limits.ProcessMemoryLimit)


def linux_policy(worker, isolated_reads, budget):
    import resource

    # Read the running executable's kernel state after its MCP handshake.
    child = worker._proc
    require(Path(child.args[4]).name == "linux_sandbox.py")
    require(("--https-only" in child.args) == isolated_reads)
    with Path(f"/proc/{child.pid}/status").open("rb") as source:
        status = source.read(65537)
    require(len(status) <= 65536)
    fields = dict(line.split(b":", 1) for line in status.splitlines() if b":" in line)
    require(fields[b"NoNewPrivs"].strip() == b"1" and fields[b"Seccomp"].strip() == b"2")
    cpus = len(os.sched_getaffinity(child.pid))
    require(1 <= cpus <= 2)
    limits = dict(no_new_privs=True, seccomp_filter=True, affinity_cpus=cpus)
    for name, which, cap in (
        ("address_space_bytes", resource.RLIMIT_AS, budget.memory_bytes),
        ("cpu_seconds", resource.RLIMIT_CPU, budget.cpu_seconds),
        ("open_files", resource.RLIMIT_NOFILE, 256),
        ("file_size_bytes", resource.RLIMIT_FSIZE, 0),
        ("core_bytes", resource.RLIMIT_CORE, 0),
    ):
        soft, hard = resource.prlimit(child.pid, which)
        require(0 <= soft <= hard <= cap)
        limits[name] = hard
    return limits


def macos_policy(worker, budget):
    # macOS has no resource.prlimit. This is a confirmed pre-exec reading,
    # distinct from a live query of the running DashDOM executable.
    require(Path(worker._proc.args[4]).name == "macos_limits.py")
    actual = worker._macos_limits
    require(isinstance(actual, dict) and actual.keys() == {
        "cpu_seconds", "open_files", "file_size_bytes", "core_bytes"
    })
    require(all(type(value) is int for value in actual.values()))
    require(1 <= actual["cpu_seconds"] <= budget.cpu_seconds and 1 <= actual["open_files"] <= 256
            and actual["file_size_bytes"] == actual["core_bytes"] == 0)
    return dict(actual, source="launcher-before-exec")


def policy(worker, mode, budget):
    require(worker._proc.poll() is None and worker.container is None)
    require("--allow-private-network" not in worker._proc.args)
    require(worker.isolated_reads is (mode == "isolated-reads"))
    if mode == "windows-job":
        return windows_policy(worker, budget)
    require(worker._job is None)
    if mode in ("linux-sandbox", "isolated-reads"):
        return linux_policy(worker, mode == "isolated-reads", budget)
    if mode == "macos-limits":
        return macos_policy(worker, budget)
    require(mode == "native")
    return {}


def windows_usage(child):
    # Reuse the repository's Win32 counter definitions. Use the live child
    # handle owned by Popen, never a new handle opened by numeric process ID.
    import ctypes as ct
    from ctypes.wintypes import FILETIME
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
    from windows_usage import MemoryCounters, kernel

    def micros(value):
        return ((value.dwHighDateTime << 32) | value.dwLowDateTime) // 10

    handle = int(child._handle)
    created, exited, system, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
    counters = MemoryCounters(cb=ct.sizeof(MemoryCounters))
    require(kernel.GetProcessTimes(handle, created, exited, system, user))
    require(kernel.K32GetProcessMemoryInfo(handle, counters, counters.cb))
    return dict(scope="through-discovery", user_cpu_us=micros(user), system_cpu_us=micros(system),
                peak_working_set_bytes=counters.PeakWorkingSetSize)


def unix_usage():
    import resource
    data = resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(scope="through-shutdown", user_cpu_us=round(data.ru_utime * 1_000_000),
                system_cpu_us=round(data.ru_stime * 1_000_000),
                peak_resident_bytes=data.ru_maxrss * (1 if sys.platform == "darwin" else 1024))


def measure(binary, mode, *, cpu_seconds=None, memory_mib=None):
    stage = "unsupported-mode"
    try:
        require(sys.platform in HOSTS and (mode == "native" or MODES.get(mode) == sys.platform))
        stage = "invalid-arguments"
        options = dict(windows_job=mode == "windows-job", linux_sandbox=mode == "linux-sandbox",
                       macos_limits=mode == "macos-limits",
                       isolated_reads=mode == "isolated-reads", cpu_seconds=cpu_seconds, memory_mib=memory_mib)
        budget = resolve_budget(**options)
        arch = architecture()
        if sys.platform != "win32":
            # RUSAGE_CHILDREN includes every reaped child. Reject reuse of
            # this process instead of attributing another launch to DashDOM.
            stage = "prior-child-usage"
            before = unix_usage()
            require(not any(before[key] for key in ("user_cpu_us", "system_cpu_us", "peak_resident_bytes")))
        stage = "startup-failed"
        binary = binary.resolve(strict=True)
        require(binary.is_file())
        started = monotonic_ns()
        worker = Worker(binary, **options)
        try:
            elapsed = (monotonic_ns() - started) // 1000
            stage = "discovery-failed"
            catalog = read_catalog(worker) if mode == "isolated-reads" else worker.tools
            names = {item["name"] for item in catalog}
            require("dashdom_navigate" in names and len(names) == len(catalog) <= 256)
            stage = "policy-unverified"
            verified = policy(worker, mode, budget)
            stage = "usage-unavailable"
            if sys.platform == "win32":
                usage = windows_usage(worker._proc)
        finally:
            previous, stage = stage, "cleanup-failed"
            worker.close()
            require(worker._proc.returncode == 0 and not worker._thread.is_alive()
                    and worker._proc.stdin.closed and worker._proc.stdout.closed
                    and (worker._job is None or worker._job.handle is None)
                    and not Path(worker.folder.name).exists())
            stage = previous

        if sys.platform != "win32":
            usage = unix_usage()
        peak = "peak_working_set_bytes" if sys.platform == "win32" else "peak_resident_bytes"
        require(usage[peak] > 0 and min(usage["user_cpu_us"], usage["system_cpu_us"]) >= 0)
        result = dict(schema=1, ok=True, os=HOSTS[sys.platform], arch=arch, mode=mode,
                      tools=len(catalog), discovery_elapsed_us=elapsed, usage=usage,
                      verified=verified, clean_shutdown=True)
        if cpu_seconds is not None or memory_mib is not None:
            # Inherited Linux ceilings can be stricter than the operator's request.
            result["requested"] = dict(cpu_seconds=budget.cpu_seconds)
            if budget.memory_mib is not None:
                result["requested"]["memory_mib"] = budget.memory_mib
        return result
    except Exception:
        # Never forward a path, PID, environment, worker response or traceback.
        return dict(schema=1, ok=False, error=stage)


def main(argv=None):
    try:
        args = options(argv)
    except ValueError:
        result = dict(schema=1, ok=False, error="invalid-arguments")
    else:
        result = measure(args.dashdom, args.mode, cpu_seconds=args.cpu_seconds, memory_mib=args.memory_mib)
    line = json.dumps(result, allow_nan=False, separators=(",", ":"), sort_keys=True)
    if len(line) + 2 > MAX_BYTES:  # ASCII JSON plus a possible Windows CRLF
        result = dict(schema=1, ok=False, error="report-too-large")
        line = json.dumps(result)
    print(line)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
