"""An unnamed Windows Job Object owned exclusively by one trusted broker."""

import ctypes as c
from ctypes.wintypes import BOOL, DWORD, FILETIME, HANDLE, LPCWSTR, LPVOID
from threading import Event, Thread
from worker_budget import resolve_budget


# winnt.h, JOBOBJECT_EXTENDED_LIMIT_INFORMATION. SIZE_T and ULONG_PTR
# follow the Python host's pointer size, independent of worker bitness.
class BasicLimits(c.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", c.c_int64), ("PerJobUserTimeLimit", c.c_int64),
        ("LimitFlags", DWORD), ("MinimumWorkingSetSize", c.c_size_t),
        ("MaximumWorkingSetSize", c.c_size_t), ("ActiveProcessLimit", DWORD),
        ("Affinity", c.c_size_t), ("PriorityClass", DWORD), ("SchedulingClass", DWORD),
    ]


class ExtendedLimits(c.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimits), ("IoInfo", c.c_uint64 * 6),
        ("ProcessMemoryLimit", c.c_size_t), ("JobMemoryLimit", c.c_size_t),
        ("PeakProcessMemoryUsed", c.c_size_t), ("PeakJobMemoryUsed", c.c_size_t),
    ]


EXTENDED_LIMIT_INFORMATION = 9
PROCESS_TIME = 0x0002
ACTIVE_PROCESS = 0x0008
PROCESS_MEMORY = 0x0100
KILL_ON_JOB_CLOSE = 0x2000
FLAGS = PROCESS_TIME | ACTIVE_PROCESS | PROCESS_MEMORY | KILL_ON_JOB_CLOSE
DEFAULT_BUDGET = resolve_budget(windows_job=True)
MEMORY_BYTES = DEFAULT_BUDGET.memory_bytes
CPU_TICKS = DEFAULT_BUDGET.cpu_seconds * 10_000_000  # User time in 100 ns ticks.

kernel = c.WinDLL("kernel32", use_last_error=True)


def api(name, result, *args):
    fn = getattr(kernel, name)
    fn.restype, fn.argtypes = result, args
    return fn


create = api("CreateJobObjectW", HANDLE, LPVOID, LPCWSTR)
configure = api("SetInformationJobObject", BOOL, HANDLE, DWORD, LPVOID, DWORD)
attach = api("AssignProcessToJobObject", BOOL, HANDLE, HANDLE)
query = api("QueryInformationJobObject", BOOL, HANDLE, DWORD, LPVOID, DWORD, c.POINTER(DWORD))
is_member = api("IsProcessInJob", BOOL, HANDLE, HANDLE, c.POINTER(BOOL))
release = api("CloseHandle", BOOL, HANDLE)
process_times = api("GetProcessTimes", BOOL, HANDLE, *([c.POINTER(FILETIME)] * 4))


def check(result):
    if not result:
        raise c.WinError(c.get_last_error())
    return result


def user_ticks(child):
    created, exited, kernel_time, user_time = (FILETIME() for _ in range(4))
    check(process_times(int(child._handle), c.byref(created), c.byref(exited),
                        c.byref(kernel_time), c.byref(user_time)))
    return (user_time.dwHighDateTime << 32) | user_time.dwLowDateTime


class WindowsJob:
    def __init__(self, *, cpu_seconds=None, memory_mib=None):
        budget = resolve_budget(windows_job=True, cpu_seconds=cpu_seconds, memory_mib=memory_mib)
        self.cpu_ticks = budget.cpu_seconds * 10_000_000
        self.memory_bytes = budget.memory_bytes
        self._stop = Event()
        self._monitor = None
        # NULL security attributes create a non-inheritable handle. Neither
        # the worker nor later children can keep this job alive by inheritance.
        self.handle = check(create(None, None))
        try:
            policy = ExtendedLimits()
            policy.BasicLimitInformation.LimitFlags = FLAGS
            policy.BasicLimitInformation.ActiveProcessLimit = 1
            policy.BasicLimitInformation.PerProcessUserTimeLimit = self.cpu_ticks
            policy.ProcessMemoryLimit = self.memory_bytes
            check(configure(self.handle, EXTENDED_LIMIT_INFORMATION, c.byref(policy), c.sizeof(policy)))
        except BaseException:
            self.close()
            raise

    def attach(self, child):
        # Use the exact CPython Popen handle. Do not reopen a numeric PID.
        check(attach(self.handle, int(child._handle)))
        if not self.contains(child):
            raise RuntimeError("Worker is outside the configured Windows job")
        actual = self.limits()
        limits = actual.BasicLimitInformation
        if (limits.LimitFlags & FLAGS != FLAGS or limits.ActiveProcessLimit != 1
                or limits.PerProcessUserTimeLimit != self.cpu_ticks
                or actual.ProcessMemoryLimit != self.memory_bytes):
            raise RuntimeError("Windows job limits could not be verified")
        # The kernel checks the job's CPU quota periodically. Short limits can
        # expire well before that check. Verify access before the MCP handshake,
        # then watch the same process handle until the worker or job closes.
        if user_ticks(child) >= self.cpu_ticks:
            raise RuntimeError("Worker CPU budget exhausted at startup")
        monitor = Thread(target=self._watch, args=(child,), daemon=True, name="DashDOM worker CPU")
        monitor.start()
        self._monitor = monitor

    def _watch(self, child):
        while not self._stop.wait(0.1):
            if child.poll() is not None:
                return
            try:
                if user_ticks(child) < self.cpu_ticks:
                    continue
            except OSError:
                # Do not continue serving if accounting is lost.
                pass
            child.kill()
            return

    def contains(self, child):
        member = BOOL()
        check(is_member(int(child._handle), self.handle, c.byref(member)))
        return bool(member.value)

    def limits(self):
        result = ExtendedLimits()
        check(query(self.handle, EXTENDED_LIMIT_INFORMATION, c.byref(result), c.sizeof(result), None))
        return result

    def close(self):
        self._stop.set()
        if self._monitor is not None:
            self._monitor.join()
            self._monitor = None
        if self.handle is not None:
            check(release(self.handle))
            self.handle = None
