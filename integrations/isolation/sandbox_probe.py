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
    # Use a dedicated, unprivileged local port that is known to accept
    # connections. The broker's read mode must deny it at the kernel layer.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    address = listener.getsockname()
    with socket.socket() as control:
        control.connect(address)
        listener.accept()[0].close()
    confine(binary, os.getppid(), isolated_reads=True)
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
    with socket.socket() as client:
        denied(lambda: client.connect(address))
    listener.close()
    denied(os.fork)
