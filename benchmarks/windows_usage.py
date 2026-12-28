"""Process-wide Win32 counters for a native Windows smoke test."""

import ctypes as ct
from ctypes.wintypes import BOOL, DWORD, FILETIME, HANDLE


class MemoryCounters(ct.Structure):
    _fields_ = [
        ("cb", DWORD),
        ("PageFaultCount", DWORD),
        ("PeakWorkingSetSize", ct.c_size_t),
        ("WorkingSetSize", ct.c_size_t),
        ("QuotaPeakPagedPoolUsage", ct.c_size_t),
        ("QuotaPagedPoolUsage", ct.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ct.c_size_t),
        ("QuotaNonPagedPoolUsage", ct.c_size_t),
        ("PagefileUsage", ct.c_size_t),
        ("PeakPagefileUsage", ct.c_size_t),
    ]


kernel = ct.WinDLL("kernel32")
kernel.OpenProcess.argtypes = [DWORD, BOOL, DWORD]
kernel.OpenProcess.restype = HANDLE
kernel.GetProcessTimes.argtypes = [HANDLE] + [ct.POINTER(FILETIME)] * 4
kernel.GetProcessTimes.restype = BOOL
kernel.K32GetProcessMemoryInfo.argtypes = [HANDLE, ct.POINTER(MemoryCounters), DWORD]
kernel.K32GetProcessMemoryInfo.restype = BOOL
kernel.CloseHandle.argtypes = [HANDLE]
kernel.CloseHandle.restype = BOOL
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def working_set_bytes(pid):
    """Current resident bytes, independent of the peak reported by usage()."""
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


def usage(pid):
    handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None, None
    try:
        created, exited, system, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
        counters = MemoryCounters(cb=ct.sizeof(MemoryCounters))
        cpu = peak = None
        if kernel.GetProcessTimes(handle, created, exited, system, user):
            ticks = sum((t.dwHighDateTime << 32) | t.dwLowDateTime for t in (system, user))
            cpu = ticks / 10_000_000
        if kernel.K32GetProcessMemoryInfo(handle, counters, counters.cb):
            peak = counters.PeakWorkingSetSize // 1024
        return cpu, peak
    finally:
        kernel.CloseHandle(handle)
