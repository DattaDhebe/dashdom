"""One approved static read over stdio. See scheduler.py for the lease contract."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
from subprocess import DEVNULL, PIPE, Popen
import sys
from threading import Thread
from time import monotonic
from urllib.parse import urlsplit

if __package__:
    from .scheduler import _name, _names, _origin, _unique, _validate_reply
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from scheduler import _name, _names, _origin, _unique, _validate_reply

if __package__ and "." in __package__:
    from ..clients.dashdom import _check_reader
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clients"))
    from dashdom import _check_reader

__all__ = ["binding", "origins"]
_PROTOCOL = "2025-11-25"
_FIELDS = {"url", "format", "index", "selector", "language", "query", "offset", "limit"}
_CONFIG = {"workspace", "revision", "resources"}
_CLAIM = {"workspace", "revision", "slot", "binding", "timeout_ms"}
_FAILED = b'{"ok":false}'


class _Unconfirmed(Exception):
    """The caller must treat this claim as lost, even if it received page data."""


def _require(condition):
    if not condition:
        raise ValueError("invalid static read")


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _decode(raw):
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    _require(type(value) is dict)
    return value


def origins(resources):
    """Validate the host's approved slots and return canonical scheduler origins."""
    _names(resources)
    result = {}
    for slot, url in resources.items():
        _require(type(url) is str and 0 < len(url) <= 8192 and len(url.encode()) <= 8192
                 and not re.search(r"[\s\x00-\x1f\x7f?#\\]|%(?![a-fA-F0-9]{2})", url))
        parts = urlsplit(url)
        host, port = _origin(f"{parts.scheme}://{parts.netloc}")
        authority = f"[{host}]" if ":" in host else host
        result[slot] = "https://" + authority + (f":{port}" if port != 443 else "")
    return result


def binding(workspace, revision, resources):
    """Hash the exact host-approved URLs as sorted compact UTF-8 JSON."""
    _require(_name(workspace) and type(revision) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", revision))
    origins(resources)
    return sha256(_encode(dict(workspace=workspace, revision=revision, resources=resources))).hexdigest()


def _remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


def _exchange(child, url, deadline):
    def send(method, params, **fields):
        frame = _encode(dict(jsonrpc="2.0", method=method, params=params, **fields))
        _remaining(deadline)
        child.stdin.write(frame + b"\n")
        child.stdin.flush()

    def request(number, method, **params):
        send(method, params, id=number)
        for _ in range(9):  # Ignore at most eight native MCP notifications.
            _remaining(deadline)
            raw = child.stdout.readline(1048577)
            _require(len(raw) <= 1048576 and raw.endswith(b"\n"))
            message = _decode(raw)
            _require(message.get("jsonrpc") == "2.0")
            if "id" not in message and message.get("method", "").startswith("notifications/"):
                continue
            _require(type(message.get("id")) is int and message["id"] == number
                     and "error" not in message and type(message.get("result")) is dict)
            return message["result"]
        raise ValueError

    info = request(1, "initialize", protocolVersion=_PROTOCOL, capabilities={},
                   clientInfo={"name": "dashdom-static-worker", "version": "1"})
    _require(info.get("protocolVersion") == _PROTOCOL)
    send("notifications/initialized", {})
    _check_reader(info, request(2, "tools/list"), _FIELDS)
    reply = request(3, "tools/call", name="dashdom_read", arguments={
        "url": url, "format": "page", "offset": 0, "limit": 4000})
    _require(reply.get("isError", False) is False)
    page = reply["structuredContent"]
    limited = page["limited"]
    _require(type(limited) is list and all(type(name) is str for name in limited))
    title = page["title"]
    # The native reader may append a truncation mark after its 512-character prefix.
    if type(title) is str and len(title) == 513 and title.endswith("…") and "title" in limited:
        title.encode("utf-8")  # Validate the entire input before dropping a character.
        title = title[:511] + "…"
    data = dict(title=title, text=page["text"], status=page["status"], limited=bool(limited))
    result = _encode(dict(ok=True, results=[dict(id=1, data=data)]))
    _validate_reply(result, 65535)  # Leave one byte for the line terminator.
    return result


def _read(binary, origin, url, deadline):
    replies = []

    def exchange():
        # This thread owns both buffered pipes. A blocked flush cannot prevent
        # the supervising thread from killing a worker at its deadline.
        try:
            with child.stdin, child.stdout:
                result = _exchange(child, url, deadline)
            replies.append(result)
        except Exception:
            pass  # No URLs, process details or native diagnostics on either stream.

    thread = Thread(target=exchange, daemon=True)
    _remaining(deadline)
    child = Popen([str(binary), "--https-only", "--allow-origin", origin, "mcp", "--access", "reader"],
                  stdin=PIPE, stdout=PIPE, stderr=DEVNULL, shell=False, close_fds=True)
    try:
        thread.start()
        thread.join(_remaining(deadline))
        _require(not thread.is_alive() and replies)
        _require(child.wait(timeout=_remaining(deadline)) == 0)
        _remaining(deadline)
        return replies[0]
    finally:
        try:
            if child.poll() is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                child.wait(timeout=1)
            if thread.ident is None:
                child.stdin.close()
                child.stdout.close()
            else:
                thread.join(timeout=1)
            if child.poll() is None or thread.is_alive() or not child.stdin.closed or not child.stdout.closed:
                raise _Unconfirmed
        except Exception:
            raise _Unconfirmed from None


def _run(argv, source):
    _require(len(argv) == 4 and set(argv[::2]) == {"--config", "--binary"})
    options = dict(zip(argv[::2], argv[1::2]))
    line = source.readline(1025)
    started = monotonic()
    _require(len(line) <= 1024 and line.endswith(b"\n") and not source.read(1))
    claim = _decode(line)
    _require(claim.keys() == _CLAIM and _name(claim["slot"]))
    timeout = claim["timeout_ms"]
    _require(type(timeout) is int and 1000 <= timeout <= 30000)
    deadline = started + timeout / 1000
    binary = Path(options["--binary"])
    _require(binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK))
    path = Path(options["--config"])
    _require(path.is_file())
    with path.open("rb") as config:
        raw = config.read(1048577)
    _require(len(raw) <= 1048576)
    host = _decode(raw)
    _require(host.keys() == _CONFIG and host["workspace"] == claim["workspace"]
             and host["revision"] == claim["revision"] and binding(**host) == claim["binding"])
    slot = claim["slot"]
    url = host["resources"][slot]
    result = _read(binary, origins({slot: url})[slot], url, deadline)
    _remaining(deadline)
    return result


def main(argv, source, sink):
    try:
        result = _run(argv, source)
    except _Unconfirmed:
        return 2
    except Exception:
        result = _FAILED
    sink.write(result + b"\n")
    sink.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.buffer, sys.stdout.buffer))
