"""Check Linux restrictions from within a disposable dedicated process."""
import ctypes
import os
from pathlib import Path
import signal
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from linux_sandbox import confine


def denied(operation):
    try:
        operation()
    except PermissionError:
        return
    raise RuntimeError("Expected a denied operation")


if __name__ == "__main__":
    binary, fixture = map(Path, sys.argv[1:])
    if fixture.read_bytes() != b"fixture":
        raise RuntimeError("Expected a readable fixture")
    libc = ctypes.CDLL(None)
    confine(binary, os.getppid())
    parent_signal = ctypes.c_int()
    if libc.prctl(2, ctypes.byref(parent_signal), 0, 0, 0) or parent_signal.value != signal.SIGKILL:
        raise RuntimeError("Missing parent death signal")
    with binary.open("rb") as allowed:
        if allowed.read(4) != b"\x7fELF":
            raise RuntimeError("Expected an ELF worker")
    denied(fixture.read_bytes)
    denied(lambda: fixture.write_bytes(b"blocked"))
    denied(lambda: fixture.with_name("output").write_bytes(b"blocked"))
    denied(lambda: os.listdir(fixture.parent))
    denied(lambda: socket.socket(socket.AF_UNIX))
    denied(os.fork)
