"""Dependency-free synchronous client for a local DashDOM MCP process."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
from subprocess import PIPE, Popen, TimeoutExpired
from threading import Lock, Thread
from time import monotonic
from urllib.parse import urlsplit

__all__ = ["DashDOM", "DashDOMError", "Tab"]


class DashDOMError(RuntimeError):
    def __init__(self, message, diagnostic=None):
        super().__init__(message)
        self.diagnostic = diagnostic


def _default_binary():
    module = Path(__file__).resolve()
    if module.name != "__init__.py":
        # Preserve single-file use from the source distribution.
        return "dashdom"

    # The installer moves .data/scripts into the environment's scripts
    # directory and updates RECORD. Use only this package's own distribution,
    # even when another DashDOM installation is earlier on PATH.
    from importlib.metadata import distributions

    executable = "dashdom.exe" if os.name == "nt" else "dashdom"
    site = module.parent.parent
    matches = set()
    for dist in distributions(name="dashdom", path=[str(site)]):
        for item in dist.files or ():
            if item.name == executable:
                candidate = Path(item.locate()).resolve()
                if candidate.is_file():
                    matches.add(candidate)
    if len(matches) != 1:
        raise DashDOMError("Cannot locate the installed DashDOM CLI. Reinstall or pass binary=PATH")
    return os.fspath(matches.pop())


def _origin_flags(origins):
    if origins is None:
        return []
    if not isinstance(origins, (list, tuple)) or not 1 <= len(origins) <= 64:
        raise ValueError("Expected 1 to 64 allowed origins")
    flags = []
    for origin in origins:
        if (not isinstance(origin, str) or len(origin.encode()) > 2048
                or not re.fullmatch(r"https?://[^/?#@*%,\\\s\x00-\x20\x7f-\x9f]+/?", origin, re.I)):
            raise ValueError("Expected an exact HTTP(S) origin")
        parts = urlsplit(origin)
        if not parts.hostname or parts.netloc.endswith(":") or parts.port == 0:
            raise ValueError("Expected an exact HTTP(S) origin")
        # Keep the input intact for the native URL and address checks.
        flags.extend(["--allow-origin", origin])
    return flags


def _name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", value):
        raise ValueError("Invalid DashDOM tab name")
    return value


def _entry(name, url, language, javascript):
    if not isinstance(url, str) or len(url) > 16384 or re.search(r"[\x00-\x20\\]", url):
        raise ValueError("Invalid tab URL")
    parsed = urlsplit(url)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.port == 0):
        raise ValueError("Expected an HTTP(S) URL without credentials")
    if (type(javascript) is not bool or not isinstance(language, str) or len(language) > 63
            or not re.fullmatch(r"[a-zA-Z]{1,8}(-[a-zA-Z0-9]{1,8})*", language)):
        raise ValueError("Invalid tab settings")
    return dict(name=_name(name), url=parsed._replace(query="", fragment="").geturl(),
                language=language, javascript=javascript)


def _profile(data):
    if (not isinstance(data, dict) or set(data) != {"version", "tabs"}
            or type(data["version"]) is not int or data["version"] != 1
            or not isinstance(data["tabs"], list) or len(data["tabs"]) > 32):
        raise ValueError("Invalid DashDOM profile")
    seen = set()
    for item in data["tabs"]:
        if (not isinstance(item, dict) or set(item) != {"name", "url", "language", "javascript"}
                or _entry(**item) != item or item["name"] in seen):
            raise ValueError("Invalid or duplicate saved tab")
        seen.add(item["name"])
    return data["tabs"]


class DashDOM:
    def __init__(self, binary=None, *, allow_private_network=False, https_only=False, allow_origins=None,
                 profile_dir=None, profile_origin=None, persist_keys=(), _child=None):
        self._saved = {}
        self._ids = 0
        self._lock = Lock()
        self._messages = Queue()
        if type(allow_private_network) is not bool or type(https_only) is not bool:
            raise ValueError("Network switches must be booleans")
        flags = ["--allow-private-network"] if allow_private_network else []
        if https_only:
            flags.append("--https-only")
        flags.extend(_origin_flags(allow_origins))
        if profile_dir is not None or profile_origin is not None or persist_keys:
            if not (profile_dir and profile_origin and isinstance(persist_keys, (list, tuple)) and persist_keys):
                raise ValueError("Expected a profile directory, origin and storage keys")
            flags.extend(["--profile-dir", os.fspath(profile_dir), "--profile-origin", profile_origin])
            for key in persist_keys:
                flags.extend(["--persist-key", _name(key)])
        if _child is not None:
            if flags:
                raise ValueError("Launch options cannot be applied to an existing worker")
            self._proc = _child
        else:
            executable = _default_binary() if binary is None else os.fspath(binary)
            self._proc = Popen([executable, *flags, "mcp"], stdin=PIPE, stdout=PIPE, shell=False)
        self._thread = Thread(target=self._listen, daemon=True)
        self._thread.start()
        try:
            version = "2025-11-25"
            info = self.server_info = self._request("initialize", protocolVersion=version, capabilities={},
                                 clientInfo={"name": "dashdom-python", "version": "1.0"})
            if info.get("protocolVersion") != version:
                raise DashDOMError("Unsupported MCP protocol")
            self._send(method="notifications/initialized")
            tools = self.tools = self._request("tools/list")["tools"]
            schema = next(t["inputSchema"] for t in tools if t["name"] == "dashdom_navigate")
            self.view = "overview" if '"overview"' in json.dumps(schema) else "text"
            self._idle = "idle_ms" in schema["properties"]
        except BaseException:
            self.close()
            raise

    def _listen(self):
        try:
            for line in self._proc.stdout:
                self._messages.put(line)
        finally:
            self._messages.put(None)

    def _send(self, **fields):
        line = json.dumps(dict(jsonrpc="2.0", **fields), allow_nan=False)
        self._proc.stdin.write((line + "\n").encode())
        self._proc.stdin.flush()

    def _request(self, method, **params):
        self._ids += 1
        self._send(id=self._ids, method=method, params=params)
        deadline = monotonic() + 70
        while True:
            try:
                raw = self._messages.get(timeout=max(0, deadline - monotonic()))
            except Empty:
                self.close()
                raise TimeoutError("DashDOM MCP timeout") from None
            if raw is None:
                raise DashDOMError("DashDOM exited before replying")
            message = json.loads(raw)
            if "id" not in message and message.get("method", "").startswith("notifications/"):
                continue
            if message.get("id") != self._ids or message.get("jsonrpc") != "2.0":
                raise DashDOMError("Mismatched MCP response")
            if "error" in message:
                raise DashDOMError(message["error"]["message"])
            return message["result"]

    def tab(self, name="default"):
        return Tab(self, _name(name))

    def save_profile(self, path):
        with self._lock:
            data = dict(version=1, tabs=list(self._saved.values()))
        with open(path, "x", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as out:
            json.dump(data, out, indent=2)

    def restore_profile(self, path):
        with Path(path).open("rb") as src:
            raw = src.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("Profile too large")
        tabs = _profile(json.loads(raw))
        return {t["name"]: self.tab(t["name"]).read(t["url"], language=t["language"],
                                                    javascript=t["javascript"]) for t in tabs}

    def close(self):
        try:
            self._proc.stdin.close()
        except OSError:
            # A worker which already exited can report EINVAL on Windows.
            pass
        try:
            self._proc.wait(timeout=3)
        except TimeoutExpired:
            self._proc.kill()
            self._proc.wait()
        self._thread.join(timeout=1)
        self._proc.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class Tab:
    def __init__(self, browser, name):
        self.browser, self.name = browser, name

    def call(self, tool, **arguments):
        b = self.browser
        if "session_id" in arguments:
            raise ValueError("Use tab(name) to choose the session")
        if "idle_ms" in arguments and not b._idle:
            raise DashDOMError("This binary does not support idle_ms")
        with b._lock:
            reply = b._request("tools/call", name=tool, arguments=dict(arguments, session_id=self.name))
            result = reply.get("structuredContent", {})
            if reply.get("isError"):
                raise DashDOMError(result.get("error", "DashDOM tool failed"), result.get("diagnostic"))
            if tool in {"dashdom_close_session", "dashdom_close_page"}:
                b._saved.pop(self.name, None)
            elif "url" in result:
                navigation = tool in {"dashdom_navigate", "dashdom_workflow"}
                settings = arguments if navigation else b._saved.get(self.name, {})
                b._saved[self.name] = _entry(self.name, result["url"], settings.get("language", "en"),
                                             settings.get("javascript", True))
            return result

    def read(self, url, **options):
        return self.call("dashdom_navigate", url=url, **{"view": self.browser.view, **options})

    def workflow(self, url, selector, **options):
        return self.call("dashdom_workflow", url=url, selector=selector, **options)

    def network(self, **options):
        return self.call("dashdom_network", **options)

    def click(self, role, name, **options):
        return self.call("dashdom_click", target={"role": role, "name": name}, **options)

    def wait(self, selector=None, **options):
        if selector is not None:
            options["selector"] = selector
        return self.call("dashdom_wait", **options)

    def close(self):
        return self.call("dashdom_close_session")
