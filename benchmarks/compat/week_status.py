"""Inspect a weekly checkpoint and its local Windows driver without starting a trial."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path, PureWindowsPath
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seven_day as week


SUFFIX = "-process.json"
EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
TICKS = 10_000_000


def ticks(when):
    delta = when - EPOCH
    return (delta.days * 86400 + delta.seconds) * TICKS + delta.microseconds * 10


def creation(stamp):
    # PowerShell StartTime.ToUniversalTime().ToString("o") retains all
    # seven decimal digits. A datetime alone would lose the last tick.
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6})(\d)(?:Z|\+00:00)", stamp)
    if not match:
        raise ValueError("Expected an exact UTC creation time")
    return ticks(week.utc(match[1] + "+00:00")) + int(match[2])


def windows_process(pid):
    """Inspect one handle for both creation time and exit state."""
    import ctypes as ct
    from ctypes.wintypes import BOOL, DWORD, FILETIME, HANDLE

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (DWORD, BOOL, DWORD)
    kernel.OpenProcess.restype = HANDLE
    kernel.GetProcessTimes.argtypes = [HANDLE] + [ct.POINTER(FILETIME)] * 4
    kernel.GetProcessTimes.restype = BOOL
    kernel.WaitForSingleObject.argtypes = (HANDLE, DWORD)
    kernel.WaitForSingleObject.restype = DWORD
    kernel.CloseHandle.argtypes = (HANDLE,)
    kernel.CloseHandle.restype = BOOL
    kernel.GetTickCount64.argtypes = ()
    kernel.GetTickCount64.restype = ct.c_ulonglong

    uptime_ms = kernel.GetTickCount64()
    # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE. No write or kill rights.
    handle = kernel.OpenProcess(0x1000 | 0x100000, False, pid)
    if not handle:
        if ct.get_last_error() == 87:  # ERROR_INVALID_PARAMETER for a missing PID
            return None, False, uptime_ms
        raise OSError("Process identity unavailable")
    try:
        start = FILETIME()
        if not kernel.GetProcessTimes(handle, start, FILETIME(), FILETIME(), FILETIME()):
            raise OSError("Creation time unavailable")
        state = kernel.WaitForSingleObject(handle, 0)
        if state not in (0, 258):  # WAIT_OBJECT_0, WAIT_TIMEOUT
            raise OSError("Exit state unavailable")
        return (start.dwHighDateTime << 32) | start.dwLowDateTime, state == 258, uptime_ms
    finally:
        kernel.CloseHandle(handle)


def inspect_driver(args, data, now):
    if sys.platform != "win32" or data.get("system") != "Windows":
        return "unverifiable", None
    sidecar = week.read(args.process)
    # Read only the two user-selected siblings. No sidecar value is ever
    # passed to the filesystem, a shell or a process launcher.
    if PureWindowsPath(sidecar["Checkpoint"]) != PureWindowsPath(args.checkpoint):
        return "unverifiable", None
    pid = week.number(sidecar["Pid"], 1, 0xffffffff)
    expected = creation(sidecar["Started"])
    if not 0 <= ticks(week.utc(data["started_utc"])) - expected <= 120 * TICKS:
        return "unverifiable", None
    actual, alive, uptime_ms = windows_process(pid)
    if actual == expected:
        return ("live" if alive else "exited"), None
    # Uptime excludes earlier boots. A forward wall-clock adjustment can
    # also produce this discrepancy. Never infer liveness from a timestamp.
    warning = None
    if ticks(now) - uptime_ms * 10_000 > expected + 120 * TICKS:
        warning = "reboot_or_clock_change"
    return ("missing" if actual is None else "pid_reused"), warning


ERRORS = (ValueError, TypeError, KeyError, OSError, OverflowError, RecursionError)


def inspect(args):
    data = week.read(args.checkpoint)
    result = week.check(data, args)
    now = datetime.now(timezone.utc)
    try:
        driver, warning = inspect_driver(args, data, now)
    except ERRORS:
        # A bad sidecar or denied query is independent of the saved evidence.
        driver, warning = "unverifiable", None
    return dict(result, driver=driver, boot_warning=warning, observed_utc=now.isoformat())


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--process", required=True, type=Path, help="Local NAME-process.json sidecar")
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--max-rss-mib", required=True)
    raw = parser.parse_args(argv)
    name = raw.process.name
    if not name.endswith(SUFFIX) or name == SUFFIX or str(raw.process).replace("\\", "/").startswith("//"):
        parser.error("Expected a local NAME-process.json path")
    checkpoint = raw.process.with_name(name.removesuffix(SUFFIX) + ".json")
    args = week.options(["check", f"--checkpoint={checkpoint}", f"--sha256={raw.sha256}",
                         f"--version={raw.version}", f"--max-rss-mib={raw.max_rss_mib}"])
    args.process = raw.process
    return args


if __name__ == "__main__":
    try:
        result = inspect(options())
    except ERRORS:
        result = dict(status="rejected", accepted=False, driver="unverifiable")
    print(json.dumps(result, indent=2))
    sys.exit(int(not result["accepted"]))
