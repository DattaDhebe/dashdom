"""An unnamed Windows Job Object owned exclusively by one trusted broker."""

import ctypes as c
from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR, LPVOID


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
MEMORY_BYTES = 768 * 1024 * 1024
CPU_TICKS = 120 * 10_000_000  # User time in 100 ns ticks.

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


def check(result):
    if not result:
        raise c.WinError(c.get_last_error())
    return result


class WindowsJob:
    def __init__(self):
        # NULL security attributes create a non-inheritable handle. Neither
        # the worker nor later children can keep this job alive by inheritance.
        self.handle = check(create(None, None))
        try:
            policy = ExtendedLimits()
            policy.BasicLimitInformation.LimitFlags = FLAGS
            policy.BasicLimitInformation.ActiveProcessLimit = 1
            policy.BasicLimitInformation.PerProcessUserTimeLimit = CPU_TICKS
            policy.ProcessMemoryLimit = MEMORY_BYTES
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
                or limits.PerProcessUserTimeLimit != CPU_TICKS
                or actual.ProcessMemoryLimit != MEMORY_BYTES):
            raise RuntimeError("Windows job limits could not be verified")

    def contains(self, child):
        member = BOOL()
        check(is_member(int(child._handle), self.handle, c.byref(member)))
        return bool(member.value)

    def limits(self):
        result = ExtendedLimits()
        check(query(self.handle, EXTENDED_LIMIT_INFORMATION, c.byref(result), c.sizeof(result), None))
        return result

    def close(self):
        if self.handle is not None:
            check(release(self.handle))
            self.handle = None
