"""Dependency-free synchronous client for a local DashDOM MCP process."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
from subprocess import PIPE, Popen, TimeoutExpired
from threading import Condition, Lock, Thread
from time import monotonic
from urllib.parse import urlsplit

__all__ = ["DashDOM", "DashDOMError", "Tab", "read_page"]

_MAX_SAFE_INTEGER = 2**53 - 1
_MCP_TIMEOUT = 70
_ID = re.compile(r"[a-zA-Z0-9_.-]{1,128}")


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


def _network_flags(https_only, allow_origins, allow_private_network):
    if type(allow_private_network) is not bool or type(https_only) is not bool:
        raise ValueError("Network switches must be booleans")
    flags = ["--allow-private-network"] if allow_private_network else []
    if https_only:
        flags.append("--https-only")
    return flags + _origin_flags(allow_origins)


def _name(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("Invalid DashDOM tab name")
    return value


def _check_revision(revision):
    if type(revision) is not int or not 1 <= revision <= _MAX_SAFE_INTEGER:
        raise ValueError("Expected a positive safe integer revision")


def _interaction_error(code, hint):
    return DashDOMError(hint, {"code": code, "stage": "interaction", "hint": hint})


def _transport_error(code, message):
    # Preserve the synchronous client's TimeoutError contract.
    error = TimeoutError(message) if code == "transport_timeout" else DashDOMError(message)
    error.diagnostic = {"stage": "transport", "code": code,
                        "hint": "Check any uncertain action outcome before starting a new browser."}
    return error


def _check_query(query, limit):
    if query is not None:
        if not isinstance(query, str) or not query.strip() or len(query.encode()) > 1024:
            raise ValueError("Invalid reader query")
        if len(" ".join(query.split())) > limit:
            raise ValueError("Reader query exceeds text limit")


def _valid_language(value):
    return (isinstance(value, str) and len(value) <= 63
            and re.fullmatch(r"[a-zA-Z]{1,8}(-[a-zA-Z0-9]{1,8})*", value) is not None)


def _entry(name, url, language, javascript):
    if not isinstance(url, str) or len(url) > 16384 or re.search(r"[\x00-\x20\\]", url):
        raise ValueError("Invalid tab URL")
    parsed = urlsplit(url)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.port == 0):
        raise ValueError("Expected an HTTP(S) URL without credentials")
    if type(javascript) is not bool or not _valid_language(language):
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


class _Stdio:
    def __init__(self, binary, flags, *, reader=False, _child=None):
        self._ids = 0
        self._stdio_closed = False
        self._shutdown = Lock()
        self._writing = Condition()
        self._outgoing = None
        self._write_failed = False
        self._messages = Queue()
        self._thread = Thread(target=self._receive, daemon=True)
        self._writer = Thread(target=self._write_loop, daemon=True)
        if _child is not None:
            if flags or reader:
                raise ValueError("Launch options cannot be applied to an existing worker")
            self._proc = _child
        else:
            executable = _default_binary() if binary is None else os.fspath(binary)
            access = ["--access", "reader"] if reader else []
            self._proc = Popen([executable, *flags, "mcp", *access], stdin=PIPE, stdout=PIPE, shell=False)
        try:
            self._thread.start()
            self._writer.start()
            version = "2025-11-25"
            info = self.server_info = self._request("initialize", protocolVersion=version, capabilities={},
                                 clientInfo={"name": "dashdom-python", "version": "1.0"})
            if not isinstance(info, dict) or info.get("protocolVersion") != version:
                raise DashDOMError("Unsupported MCP protocol")
            self._send(method="notifications/initialized")
            self._catalog = self._request("tools/list")
        except BaseException as error:
            self._close_after_error(error)
            raise

    def _receive(self):
        # The isolation broker overrides _listen to bound the reply stream.
        try:
            self._listen()
        finally:
            self._proc.stdout.close()

    def _listen(self):
        try:
            for line in self._proc.stdout:
                self._messages.put(line)
        finally:
            self._messages.put(None)

    def _write_loop(self):
        # Only this thread touches buffered stdin. Closing a pipe from another
        # thread can block on a write holding the stream's internal lock.
        stream = self._proc.stdin
        try:
            while True:
                with self._writing:
                    self._writing.wait_for(lambda: self._stdio_closed or self._outgoing is not None)
                    if self._stdio_closed:
                        return
                    line, deadline = self._outgoing
                    if monotonic() >= deadline:
                        self._outgoing = None
                        self._writing.notify_all()
                        return
                stream.write(line)
                stream.flush()
                del line
                with self._writing:
                    self._outgoing = None
                    self._writing.notify_all()
        except (OSError, ValueError):
            with self._writing:
                self._write_failed = True
                self._writing.notify_all()
        finally:
            try:
                stream.close()
            except OSError:
                # An already exited worker can report EINVAL on Windows.
                pass

    def _send(self, *, _deadline=None, **fields):
        if _deadline is None:
            _deadline = monotonic() + _MCP_TIMEOUT
        line = (json.dumps(dict(jsonrpc="2.0", **fields), allow_nan=False) + "\n").encode()
        # The synchronous transport has a single caller and one write slot.
        # Its shutdown gate is independent of the Tab.call lock.
        with self._writing:
            if self._stdio_closed:
                raise _transport_error("transport_closed", "DashDOM is closed")
            failed = False
            remaining = _deadline - monotonic()
            if remaining > 0:
                self._outgoing = (line, _deadline)
                self._writing.notify_all()
                sent = self._writing.wait_for(
                    lambda: self._outgoing is None or self._write_failed, timeout=remaining)
                if self._stdio_closed:
                    raise _transport_error("transport_closed", "DashDOM is closed")
                if sent and monotonic() < _deadline:
                    if not self._write_failed:
                        return
                    failed = True
                # Withdraw an expired write before the writer can claim it.
                self._outgoing = None
        if failed:
            raise self._close_after_error(_transport_error("transport_error", "DashDOM pipe write failed"))
        raise self._close_after_error(_transport_error("transport_timeout", "DashDOM MCP timeout"))

    def _request(self, method, **params):
        self._ids += 1
        deadline = monotonic() + _MCP_TIMEOUT
        self._send(_deadline=deadline, id=self._ids, method=method, params=params)
        while True:
            try:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise Empty
                raw = self._messages.get(timeout=remaining)
                # A notified reader can reacquire the queue lock after expiry.
                if monotonic() >= deadline:
                    raise Empty
            except Empty:
                raise self._close_after_error(_transport_error("transport_timeout", "DashDOM MCP timeout")) from None
            if self._stdio_closed:
                raise _transport_error("transport_closed", "DashDOM is closed")
            if raw is None:
                raise self._close_after_error(DashDOMError("DashDOM exited before replying"))
            message = json.loads(raw)
            if "id" not in message and message.get("method", "").startswith("notifications/"):
                continue
            if message.get("id") != self._ids or message.get("jsonrpc") != "2.0":
                raise DashDOMError("Mismatched MCP response")
            if "error" in message:
                raise DashDOMError(message["error"]["message"])
            return message["result"]

    def _close_after_error(self, error):
        # A secondary cleanup failure must not replace the caller's original
        # transport diagnostic or expose subprocess arguments.
        try:
            self.close()
        except Exception:
            note = "DashDOM worker cleanup also failed."
            if note not in getattr(error, "__notes__", ()):
                error.add_note(note)
        return error

    def close(self):
        """Stop new calls and wake waiters. In-flight actions may already have run."""
        with self._shutdown:
            with self._writing:
                if self._stdio_closed:
                    return
                self._stdio_closed = True
                self._outgoing = None
                self._writing.notify_all()
            self._messages.put(None)
            # Handle partial startup before either pipe thread took ownership.
            if self._writer.ident is None:
                self._proc.stdin.close()
            if self._thread.ident is None:
                self._proc.stdout.close()
            try:
                try:
                    self._proc.wait(timeout=3)
                except TimeoutExpired:
                    self._proc.kill()
                    try:
                        self._proc.wait(timeout=3)
                    except TimeoutExpired:
                        raise _transport_error("transport_error", "DashDOM did not exit") from None
            finally:
                for thread in (self._writer, self._thread):
                    if thread.ident is not None:
                        thread.join(timeout=1)
            if self._writer.is_alive() or self._thread.is_alive():
                raise _transport_error("transport_error", "DashDOM pipe shutdown timed out")

    def __enter__(self):
        return self

    def __exit__(self, kind, error, _):
        if kind is None:
            self.close()
        else:
            self._close_after_error(error)


def _check_reader(info, catalog, fields):
    server = info.get("serverInfo")
    tools = catalog.get("tools") if isinstance(catalog, dict) else None
    if (not isinstance(server, dict) or server.get("name") != "dashdom-reader"
            or not isinstance(tools, list) or len(tools) != 1 or not isinstance(tools[0], dict)
            or catalog.get("nextCursor") is not None or tools[0].get("name") != "dashdom_read"):
        raise DashDOMError("Expected a native DashDOM reader with only dashdom_read")
    hints = tools[0].get("annotations")
    schema = tools[0].get("inputSchema")
    if (not isinstance(hints, dict) or hints.get("readOnlyHint") is not True
            or hints.get("destructiveHint") is not False
            or not isinstance(schema, dict) or schema.get("type") != "object"
            or schema.get("additionalProperties") is not False or schema.get("required") != ["url"]
            or not isinstance(schema.get("properties"), dict) or schema["properties"].keys() != fields):
        raise DashDOMError("Unexpected dashdom_read contract")


def read_page(url, *, binary=None, https_only=False, allow_origins=None, allow_private_network=False,
              format="page", index=None, selector=None, language=None, query=None, offset=0, limit=None):
    """Read a fresh static document with the native reader, without scripts or shared cookies.

    Use selector or query with page format, or index with table format.
    Each call, including continuation via offset, starts a new reader process.
    """
    flags = _network_flags(https_only, allow_origins, allow_private_network)
    if (not isinstance(url, str) or not re.match(r"https?://", url, re.I) or len(url.encode()) > 8192
            or not isinstance(format, str) or format not in ("page", "article", "table")
            or (index is not None and format != "table")
            or (format != "page" and (selector is not None or query is not None))):
        raise ValueError("Invalid reader URL or format options")
    for value in (offset, index if index is not None else 0):
        if type(value) is not int or not 0 <= value <= _MAX_SAFE_INTEGER:
            raise ValueError("Invalid reader offset or table index")
    if limit is not None and (type(limit) is not int or not 1 <= limit <= (4000 if format == "page" else 20)):
        raise ValueError("Invalid reader limit")
    if selector is not None and (not isinstance(selector, str) or not selector.strip()
                                 or len(selector.encode()) > 1024):
        raise ValueError("Invalid reader selector")
    _check_query(query, limit or 4000)
    if language is not None and not _valid_language(language):
        raise ValueError("Invalid reader language")

    fields = dict(url=url, format=format, index=index, selector=selector, language=language,
                  query=query, offset=offset, limit=limit)
    with _Stdio(binary, flags, reader=True) as reader:
        _check_reader(reader.server_info, reader._catalog, fields.keys())
        arguments = {k: v for k, v in fields.items() if v is not None}
        reply = reader._request("tools/call", name="dashdom_read", arguments=arguments)
        if not isinstance(reply, dict) or not isinstance(reply.get("structuredContent"), dict):
            raise DashDOMError("Missing structured reader response")
        result = reply["structuredContent"]
        if reply.get("isError"):
            raise DashDOMError(result.get("error", "DashDOM read failed"), result.get("diagnostic"))
        return result


class DashDOM(_Stdio):
    def __init__(self, binary=None, *, allow_private_network=False, https_only=False, allow_origins=None,
                 profile_dir=None, profile_origin=None, persist_keys=(), _child=None):
        self._saved = {}
        self._lock = Lock()
        self._click_ids = set()
        self._click_lock = Lock()
        flags = _network_flags(https_only, allow_origins, allow_private_network)
        if profile_dir is not None or profile_origin is not None or persist_keys:
            if not (profile_dir and profile_origin and isinstance(persist_keys, (list, tuple)) and persist_keys):
                raise ValueError("Expected a profile directory, origin and storage keys")
            flags.extend(["--profile-dir", os.fspath(profile_dir), "--profile-origin", profile_origin])
            for key in persist_keys:
                flags.extend(["--persist-key", _name(key)])
        super().__init__(binary, flags, _child=_child)
        try:
            self.tools = self._catalog["tools"]
            schema = next(t["inputSchema"] for t in self.tools if t["name"] == "dashdom_navigate")
            self.view = "overview" if '"overview"' in json.dumps(schema) else "text"
            self._idle = "idle_ms" in schema["properties"]
            click = next((t.get("inputSchema") for t in self.tools if t["name"] == "dashdom_click"), None)
            fields = click.get("properties") if isinstance(click, dict) else None
            self._click_revision = isinstance(fields, dict) and isinstance(fields.get("revision"), dict)
        except BaseException as error:
            self._close_after_error(error)
            raise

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

    def text_window(self, *, query=None, limit=4000, offset=0, revision=None):
        """Read one text window. If restarted, discard earlier windows from the old revision."""
        if type(limit) is not int or not 1 <= limit <= 4000:
            raise ValueError("Expected a text limit from 1 to 4000")
        if type(offset) is not int or not 0 <= offset <= _MAX_SAFE_INTEGER:
            raise ValueError("Expected a nonnegative text offset")
        _check_query(query, limit)
        args = dict(limit=limit, offset=offset)
        if query is not None:
            args["query"] = query
        if offset or revision is not None:
            _check_revision(revision)
            args["revision"] = revision
        try:
            page = self.call("dashdom_text", **args)
        except DashDOMError as exc:
            if (revision is None or not isinstance(exc.diagnostic, dict)
                    or exc.diagnostic.get("code") != "stale_reference"):
                raise
            del args["revision"]
            args["offset"] = 0
            return {"restarted": True, "page": self.call("dashdom_text", **args)}
        if revision is not None and (type(page.get("revision")) is not int or page["revision"] != revision):
            raise _interaction_error("revision_mismatch",
                                     "Discard the text window. The worker returned a different revision.")
        return {"restarted": False, "page": page}

    def workflow(self, url, selector, **options):
        return self.call("dashdom_workflow", url=url, selector=selector, **options)

    def network(self, **options):
        return self.call("dashdom_network", **options)

    def click(self, role, name, **options):
        return self.call("dashdom_click", target={"role": role, "name": name}, **options)

    def click_once(self, action_id, role, name, *, revision, view="overview"):
        """Try a named click once per browser-local ID, even if its outcome is uncertain."""
        if type(action_id) is not str or not _ID.fullmatch(action_id):
            raise ValueError("Invalid DashDOM action ID")
        _check_revision(revision)
        roles = ("button", "link", "textbox", "combobox", "listbox", "checkbox", "radio")
        if (not isinstance(role, str) or role.strip() not in roles
                or not isinstance(name, str) or not name.strip() or len(name.encode()) > 1024):
            raise ValueError("Invalid DashDOM click target")
        if not isinstance(view, str) or view not in ("full", "summary", "text", "refs", "overview", "markdown"):
            raise ValueError("Invalid DashDOM click view")
        if not self.browser._click_revision:
            raise _interaction_error("unsupported_revision", "Use a worker that supports revision checks for clicks.")

        # Reserve before dispatch. A second caller can fail immediately even
        # while the first is waiting for the MCP transport lock or its reply.
        with self.browser._click_lock:
            used = self.browser._click_ids
            if action_id in used:
                raise _interaction_error("duplicate_action",
                                         "This click ID was already used. Check the page before proceeding.")
            if len(used) >= 1024:
                raise _interaction_error("action_limit", "This browser has reached its limit of 1024 click IDs.")
            used.add(action_id)
        return self.click(role, name, revision=revision, view=view)

    def wait(self, selector=None, **options):
        if selector is not None:
            options["selector"] = selector
        return self.call("dashdom_wait", **options)

    def close(self):
        return self.call("dashdom_close_session")
