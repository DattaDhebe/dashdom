"""Measure five fresh DashDOM MCP launches and idle resident memory, with no page loads."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import re
from statistics import median
import subprocess
import sys
import time

# Keep all new measuring code outside the frozen top-level v1 harness.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp_client import Worker

RUNS = 5
IDLE_MS = 200
# Decimal MB, strict thresholds. Do not round a sample before comparison.
TARGETS = {"startup_median_ms": 20, "idle_resident_median_bytes": 20_000_000,
           "executable_bytes": 15_000_000}


def resident_bytes(pid):
    if sys.platform == "win32":
        import ctypes as ct
        from windows_usage import kernel, MemoryCounters, PROCESS_QUERY_LIMITED_INFORMATION
        handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            counters = MemoryCounters(cb=ct.sizeof(MemoryCounters))
            if kernel.K32GetProcessMemoryInfo(handle, counters, counters.cb):
                return counters.WorkingSetSize
            return None
        finally:
            kernel.CloseHandle(handle)
    if sys.platform == "linux":
        status = Path(f"/proc/{pid}/status").read_bytes()
        match = re.search(rb"^VmRSS:[ \t]+(\d+)[ \t]+kB$", status, re.MULTILINE)
        return int(match[1]) * 1024 if match else None
    if sys.platform == "darwin":
        kib = subprocess.check_output(["/bin/ps", "-p", str(pid), "-o", "rss="],
                                      stderr=subprocess.DEVNULL, timeout=5)
        return int(kib) * 1024
    return None


def sample(binary):
    # Worker times from just before Popen through parsing tools/list, including
    # initialize and notifications/initialized. Its loopback flag is unused.
    worker = Worker("dashdom", binary, subprocess.DEVNULL)
    try:
        info = worker.handshake()
        version = info["server"]["version"]
        if ("dashdom_navigate" not in info["tools"] or info["cold_ns"] <= 0
                or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.+-]{1,48})?", version)):
            raise ValueError("Unexpected server")
        time.sleep(IDLE_MS / 1000)
        size = resident_bytes(worker.proc.pid)
        if worker.proc.poll() is not None or not size or size < 0:
            raise RuntimeError("Current memory unavailable")
        result = {"startup_ns": info["cold_ns"], "idle_resident_bytes": size}
    finally:
        clean = worker.close()
    if not clean:
        raise RuntimeError("Unclean shutdown")
    return version, result


def measure(path, build):
    binary = path.resolve(strict=True)
    before = binary.stat()
    if not binary.is_file() or before.st_size <= 0:
        raise ValueError("Expected an executable")
    samples = []
    versions = set()
    started = datetime.now(timezone.utc).isoformat()
    for _ in range(RUNS):
        version, result = sample(binary)
        samples.append(result)
        versions.add(version)
    # Hash only after startup measurements to avoid warming caches for run one.
    with binary.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    after = binary.stat()
    if (len(versions) != 1 or before.st_ino != after.st_ino
            or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns):
        raise RuntimeError("Executable changed")
    metrics = {
        "startup_median_ms": median(s["startup_ns"] for s in samples) / 1_000_000,
        "idle_resident_median_bytes": median(s["idle_resident_bytes"] for s in samples),
        "executable_bytes": before.st_size,
    }
    return {
        "status": "measured", "started_utc": started,
        "system": platform.system(), "architecture": platform.machine(),
        "build_label": build, "version": versions.pop(), "executable_sha256": digest,
        "startup_scope": "process launch through MCP initialize and tools/list",
        "idle_metric": "working set" if sys.platform == "win32" else "RSS",
        "idle_delay_ms": IDLE_MS, "pages_loaded": 0, "samples": samples,
        "metrics": metrics, "targets_strictly_below": TARGETS,
        "met": {key: metrics[key] < limit for key, limit in TARGETS.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", required=True, type=Path)
    parser.add_argument("--build", choices=("debug", "release"), default="unspecified",
                        help="Annotate results with the supplied build label")
    parser.add_argument("--enforce", action="store_true", help="Exit 1 for unmet targets")
    args = parser.parse_args()
    try:
        result = measure(args.dashdom, args.build)
    except Exception as error:
        # Never publish file names, MCP error payloads or incomplete medians.
        print(json.dumps({"status": "unavailable", "reason": type(error).__name__}))
        return 2
    print(json.dumps(result, indent=2))
    return int(args.enforce and not all(result["met"].values()))


if __name__ == "__main__":
    sys.exit(main())
