"""Single-threaded Linux worker launcher. Any failed restriction prevents exec."""
import argparse
import ctypes as c
import errno
import os
import signal
import stat
import sys

# The broker starts this script with -I, without the script's directory on sys.path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from worker_budget import add_budget_arguments, resolve_budget


# Linux UAPI. These syscall numbers agree on x86_64 and aarch64.
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446
PR_SET_PDEATHSIG, PR_SET_NO_NEW_PRIVS = 1, 38
PR_GET_SECCOMP, PR_GET_NO_NEW_PRIVS = 21, 39
EXECUTE, READ_FILE = 1, 4
RULE_PATH_BENEATH, RULE_NET_PORT = 1, 2
BIND_TCP, CONNECT_TCP = 1, 2
RUNTIMES = {
    "x86_64": ("/lib64/ld-linux-x86-64.so.2", "/lib/x86_64-linux-gnu/"),
    "aarch64": ("/lib/ld-linux-aarch64.so.1", "/lib/aarch64-linux-gnu/"),
}
LIBRARIES = ("libgcc_s.so.1", "libc.so.6", "libm.so.6", "libpthread.so.0",
             "libstdc++.so.6", "libdl.so.2", "librt.so.1", "libresolv.so.2",
             "libnss_files.so.2", "libnss_dns.so.2")
CONFIG = ("/etc/ld.so.cache", "/etc/nsswitch.conf", "/etc/gai.conf",
          "/etc/hosts", "/etc/host.conf", "/etc/resolv.conf")


class PathRule(c.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", c.c_uint64), ("parent_fd", c.c_int32)]


class PortRule(c.Structure):
    _fields_ = [("allowed_access", c.c_uint64), ("port", c.c_uint64)]


class Comparison(c.Structure):
    _fields_ = [("arg", c.c_uint), ("op", c.c_int), ("a", c.c_uint64), ("b", c.c_uint64)]


def checked(result):
    if result < 0:
        error = c.get_errno()
        raise OSError(error, os.strerror(error))
    return result


def filesystem(libc, binary, *, isolated_reads=False):
    # ABI 4 handles file truncation, cross-directory references and TCP bind.
    abi = checked(libc.syscall(CREATE_RULESET, None, 0, 1))
    if abi < 4:
        raise RuntimeError("Landlock ABI 4 or later required")
    fs_bits = 16 if abi >= 5 else 15  # Include device ioctl where supported.
    net = BIND_TCP | CONNECT_TCP if isolated_reads else BIND_TCP
    attrs = [(1 << fs_bits) - 1, net]  # Handled rights are denied until explicitly granted.
    if abi >= 6:
        attrs.append(3)  # Restrict signals and abstract UNIX sockets to this domain.
    rules = (c.c_uint64 * len(attrs))(*attrs)
    policy = checked(libc.syscall(CREATE_RULESET, c.byref(rules), c.sizeof(rules), 0))
    try:
        def allow(path, rights, *, required=False, runtime=False):
            try:
                fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
            except FileNotFoundError:
                if required:
                    raise
                return
            try:
                info = os.fstat(fd)
                mode = info.st_mode
                if not stat.S_ISREG(mode) or mode & (stat.S_ISUID | stat.S_ISGID):
                    raise ValueError("Only unprivileged regular files can be allowed")
                # Ubuntu's loader and libraries can be symlinks. Validate the
                # resolved file on the same descriptor we give to Landlock.
                if runtime and (info.st_uid != 0 or mode & (stat.S_IWGRP | stat.S_IWOTH)):
                    raise ValueError("Expected a root-owned runtime file writable only by its owner")
                rule = PathRule(rights, fd)
                checked(libc.syscall(ADD_RULE, policy, RULE_PATH_BENEATH, c.byref(rule), 0))
            finally:
                os.close(fd)

        if isolated_reads:
            https = PortRule(CONNECT_TCP, 443)
            checked(libc.syscall(ADD_RULE, policy, RULE_NET_PORT, c.byref(https), 0))
        loader, libraries = RUNTIMES[os.uname().machine]
        allow(binary, READ_FILE | EXECUTE, required=True)
        allow(loader, READ_FILE | EXECUTE, runtime=True)
        for name in LIBRARIES:
            allow(libraries + name, READ_FILE, runtime=True)
        for path in CONFIG:
            allow(path, READ_FILE)
        checked(libc.syscall(RESTRICT_SELF, policy, 0))
    finally:
        os.close(policy)


def filter_syscalls():
    """Deny process creation and selected operations outside Landlock's file rules."""
    lib = c.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_rule_add_array.argtypes = [
        c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Comparison)]
    lib.seccomp_release.argtypes = lib.seccomp_load.argtypes = [c.c_void_p]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("Cannot initialize seccomp")
    try:
        def deny(name, condition=None, error=errno.EPERM):
            # Ubuntu libseccomp versions can predate the fchmodat2 name.
            number = 452 if name == "fchmodat2" else lib.seccomp_syscall_resolve_name(name.encode("ascii"))
            if number < 0 or lib.seccomp_rule_add_array(
                    ctx, 0x50000 | error, number, int(condition is not None),
                    c.byref(condition) if condition is not None else None) != 0:
                raise RuntimeError(f"Cannot filter {name}")

        # The arm64 syscall table has no standalone fork, vfork or legacy
        # file operations. The corresponding clone and *at calls are below.
        if os.uname().machine == "x86_64":
            for name in "fork vfork chmod chown lchown utime utimes futimesat".split():
                deny(name)
        for name in (
            "unshare setns ptrace process_vm_readv process_vm_writev pidfd_getfd "
            "pidfd_send_signal kill tkill rt_sigqueueinfo rt_tgsigqueueinfo "
            "mount umount2 pivot_root chroot open_by_handle_at bpf perf_event_open "
            "io_uring_setup userfaultfd keyctl add_key request_key "
            "sched_setaffinity sched_setattr sched_setscheduler sched_setparam setpriority "
            "fchmod fchmodat fchmodat2 fchown fchownat utimensat "
            "setxattr fsetxattr lsetxattr removexattr fremovexattr lremovexattr"
        ).split():
            deny(name)
        # libc falls back to clone for pthreads. Permit only CLONE_THREAD.
        deny("clone3", error=errno.ENOSYS)
        deny("clone", Comparison(0, 7, 0x10000, 0))  # SCMP_CMP_MASKED_EQ
        deny("tgkill", Comparison(0, 1, os.getpid(), 0))  # SCMP_CMP_NE
        deny("prlimit64", Comparison(0, 1, 0, 0))  # Only the current process via PID 0.
        deny("prctl", Comparison(0, 4, PR_SET_PDEATHSIG, 0))
        deny("socket", Comparison(0, 4, 1, 0))  # SCMP_CMP_EQ, AF_UNIX
        if lib.seccomp_load(ctx) != 0:
            raise RuntimeError("Cannot load seccomp")
    finally:
        lib.seccomp_release(ctx)


def _limit_resources(resource, budget):
    for which, maximum in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 0),
                           (resource.RLIMIT_AS, budget.memory_bytes), (resource.RLIMIT_NOFILE, 256),
                           (resource.RLIMIT_CPU, budget.cpu_seconds)):
        soft, hard = resource.getrlimit(which)
        limit = min(x for x in (soft, hard, maximum) if x != resource.RLIM_INFINITY)
        resource.setrlimit(which, (limit, limit))
        if resource.getrlimit(which) != (limit, limit):
            raise RuntimeError("Could not verify worker resource limit")


def confine(binary, parent, *, isolated_reads=False, cpu_seconds=None, memory_mib=None):
    budget = resolve_budget(linux_sandbox=True, cpu_seconds=cpu_seconds, memory_mib=memory_mib)
    if sys.platform != "linux" or os.uname().machine not in RUNTIMES or c.sizeof(c.c_void_p) != 8:
        raise RuntimeError("Native sandbox requires Linux x86_64 or aarch64")
    if os.geteuid() == 0:
        raise RuntimeError("Run the broker as an unprivileged user")
    import resource

    libc = c.CDLL(None, use_errno=True)
    libc.syscall.restype = c.c_long
    checked(libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0))
    if os.getppid() != parent:
        raise RuntimeError("Worker parent exited")
    checked(libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:2])
    if not 1 <= len(os.sched_getaffinity(0)) <= 2:
        raise RuntimeError("Could not verify worker CPU affinity")
    _limit_resources(resource, budget)
    filter_syscalls()
    if (libc.prctl(PR_GET_NO_NEW_PRIVS, 0, 0, 0, 0) != 1
            or libc.prctl(PR_GET_SECCOMP, 0, 0, 0, 0) != 2):
        raise RuntimeError("Could not verify sandbox restrictions")
    filesystem(libc, binary, isolated_reads=isolated_reads)


def launch(argv):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    add_budget_arguments(parser)
    parser.add_argument("parent", type=int)
    parser.add_argument("binary")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    confine(args.binary, args.parent, isolated_reads="--https-only" in args.arguments,
            cpu_seconds=args.cpu_seconds, memory_mib=args.memory_mib)
    os.execv(args.binary, [args.binary, *args.arguments])


if __name__ == "__main__":
    launch(sys.argv[1:])
