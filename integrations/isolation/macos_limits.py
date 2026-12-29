"""Set and confirm per-process resource limits in a fresh macOS launcher."""
import os
from pathlib import Path
import selectors
import struct
import subprocess
import sys

# The broker starts this script with -I -B -S.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from worker_budget import resolve_budget


# The launcher reports four bounded integers on a private pipe. No page,
# tool, environment or worker stdout data participates in this exchange.
FIELDS = ("cpu_seconds", "open_files", "file_size_bytes", "core_bytes")
RECORD = struct.Struct("!4H")


def _limits(api, cpu_seconds, *, apply=False):
    budget = resolve_budget(macos_limits=True, cpu_seconds=cpu_seconds)
    values = {}
    for name, which, cap in (
        ("cpu_seconds", api.RLIMIT_CPU, budget.cpu_seconds),
        ("open_files", api.RLIMIT_NOFILE, 256),
        ("file_size_bytes", api.RLIMIT_FSIZE, 0),
        ("core_bytes", api.RLIMIT_CORE, 0),
    ):
        soft, hard = api.getrlimit(which)
        limit = min(x for x in (soft, hard, cap) if x != api.RLIM_INFINITY)
        if limit < 0 or (cap and not limit):
            raise RuntimeError("Unusable inherited macOS worker limit")
        if apply:
            api.setrlimit(which, (limit, limit))
            if api.getrlimit(which) != (limit, limit):
                raise RuntimeError("Could not verify macOS worker limit")
        values[name] = limit
    return values


def _confirm(fd, expected):
    with selectors.DefaultSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        if not selector.select(timeout=10):
            raise TimeoutError("macOS worker did not confirm its limits")
        # One fixed-size write is smaller than PIPE_BUF. Empty or incomplete
        # data means the launcher failed before its checks finished.
        record = os.read(fd, RECORD.size + 1)
    if len(record) != RECORD.size:
        raise RuntimeError("Missing macOS limit confirmation")
    actual = dict(zip(FIELDS, RECORD.unpack(record)))
    if actual != expected:
        raise RuntimeError("macOS worker limits do not match the request")
    return actual


def start(command, cpu_seconds, **options):
    """Retain responsibility for the child until its limits have been checked."""
    if sys.platform != "darwin":
        raise ValueError("macOS resource limits require a native macOS worker")
    import resource

    expected = _limits(resource, cpu_seconds)
    child = None
    try:
        reader, writer = os.pipe()
        try:
            try:
                if writer < 3:
                    raise RuntimeError("A dedicated confirmation pipe is required")
                launcher = [sys.executable, "-I", "-B", "-S", str(Path(__file__).resolve()),
                            str(writer), str(cpu_seconds), *command]
                child = subprocess.Popen(launcher, pass_fds=(writer,), **options)
            finally:
                os.close(writer)
            return child, _confirm(reader, expected)
        finally:
            os.close(reader)
    except BaseException:
        if child is not None:
            with child:
                child.kill()
        raise


def launch(fd, cpu_seconds, command):
    if sys.platform != "darwin" or fd < 3 or not command:
        raise ValueError("Invalid macOS worker launch")
    import resource

    try:
        actual = _limits(resource, cpu_seconds, apply=True)
        record = RECORD.pack(*(actual[key] for key in FIELDS))
        if os.write(fd, record) != RECORD.size:
            raise RuntimeError("Incomplete macOS limit confirmation")
    finally:
        os.close(fd)
    os.execv(command[0], command)


if __name__ == "__main__":
    launch(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:])
