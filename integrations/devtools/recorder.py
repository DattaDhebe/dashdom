"""Optional recorder for one SDK tab. Trace replay only validates local data.

at_us records host-side completion or observation relative to recorder startup.
Network timing is relative to the document's own clock. Document and revision
are local ordinals. Changes compare retained snapshots between explicit samples.
"""
from collections import deque
import json
import os
from pathlib import Path
import sys
from threading import Lock
from time import monotonic_ns, time_ns

MAX_EVENTS = 1024
MAX_TRACE_BYTES = 512 * 1024
MAX_INTEGER = 2**53 - 1
TOOLS = frozenset("dashdom_" + name for name in (
    "article", "changes", "click", "click_link", "close_page", "close_session", "controls", "extract",
    "fill", "go_back", "go_forward", "history", "interact", "navigate", "network", "press", "select",
    "snapshot", "table", "text", "wait", "workflow",
))
STAGES = {
    "profile": "storage", "policy": "request", "dns": "request", "http": "request",
    "redirect": "request", "limit": "request", "url": "navigation", "no_page": "navigation",
    "history": "navigation", "timeout": "wait", "javascript": "script", "stale_reference": "interaction",
    "selector": "document", "document": "document", "unknown": "client",
}
RESOURCES = frozenset(("Fetch", "XHR", "Worker", "EventSource", "WebSocket"))
LEVELS = frozenset(("log", "warn", "info", "error", "debug"))
TAGS = frozenset((
    "html head title body header nav main article section aside footer div span p h1 h2 h3 h4 h5 h6 "
    "a img ul ol li table thead tbody tr th td form label input button textarea select iframe other"
).split())
FIELDS = {
    "call": "kind at_us tool duration_us ok code stage".split(),
    "console": "kind at_us document id level argc".split(),
    "request": "kind at_us document id method resource status cancelled start_us duration_us elapsed_us".split(),
    "sample": ("kind at_us document revision status history redirects controls changed removed "
               "text_changed title_changed scheduled truncated console_dropped cpu_us rss_bytes").split(),
}


def _require(condition):
    if not condition:
        raise ValueError("Invalid DashDOM trace")


def _number(value, low=0, high=MAX_INTEGER):
    _require(type(value) is int and low <= value <= high)
    return value


def _check_structure(tree):
    _require(type(tree) is dict and tree.keys() == {"nodes", "truncated"})
    nodes = tree["nodes"]
    _require(type(tree["truncated"]) is bool and type(nodes) is list and 1 <= len(nodes) <= 128)
    path = []
    for index, node in enumerate(nodes):
        _require(type(node) is dict and node.keys() == {"parent", "tag"})
        parent, tag = node["parent"], node["tag"]
        _require(type(tag) is str and tag in TAGS)
        if index == 0:
            _require(parent is None and tag == "html")
        else:
            _number(parent, high=index - 1)
            # Preorder cannot return to a subtree that has already ended.
            while path and path[-1] != parent:
                path.pop()
            _require(path and len(path) < 32)
            _require(nodes[parent]["tag"] not in ("input", "textarea", "select", "iframe"))
        path.append(index)


def _copy_event(row):
    copy = dict(row)
    if "structure" in row:
        tree = row["structure"]
        copy["structure"] = dict(tree, nodes=[dict(node) for node in tree["nodes"]])
    return copy


def _check_event(row):
    _require(type(row) is dict and type(row.get("kind")) is str)
    kind = row["kind"]
    _require(kind in FIELDS)
    fields = set(FIELDS[kind])
    if kind == "sample" and "structure" in row:
        fields.add("structure")
        _check_structure(row["structure"])
    _require(row.keys() == fields)
    _number(row["at_us"])
    if kind == "call":
        _require(type(row["tool"]) is str and (row["tool"] in TOOLS or row["tool"] == "other"))
        _number(row["duration_us"], high=row["at_us"])
        _require(type(row["ok"]) is bool)
        if row["ok"]:
            _require(row["code"] is None and row["stage"] is None)
        else:
            _require(type(row["code"]) is str and row["code"] in STAGES
                     and row["stage"] == STAGES[row["code"]])
        return
    _number(row["document"], 1)
    if kind == "console":
        _number(row["id"], 1)
        _number(row["argc"], high=2**32 - 1)
        _require(type(row["level"]) is str and row["level"] in LEVELS)
        return
    if kind == "request":
        _number(row["id"], 1)
        _require(row["method"] in ("GET", "POST") and type(row["resource"]) is str
                 and row["resource"] in RESOURCES and type(row["cancelled"]) is bool)
        if row["status"] is not None:
            _number(row["status"], 100, 999)
            _require(not row["cancelled"])
        timing = (row["start_us"], row["duration_us"], row["elapsed_us"])
        if any(value is not None for value in timing):
            start, duration, elapsed = map(_number, timing)
            _require(start + duration <= elapsed)
        return
    _number(row["revision"], 1)
    _number(row["status"], 100, 999)
    _number(row["history"], 1, 50)
    _number(row["redirects"], high=32)
    _number(row["controls"], high=100)
    _require(type(row["scheduled"]) is bool and type(row["truncated"]) is bool)
    if row["changed"] is None:
        _require(row["removed"] is None and row["text_changed"] is None and row["title_changed"] is None)
    else:
        _number(row["changed"], high=100)
        _number(row["removed"], high=100)
        _require(type(row["text_changed"]) is bool and type(row["title_changed"]) is bool)
    for name in ("console_dropped", "cpu_us", "rss_bytes"):
        if row[name] is not None:
            _number(row[name])


def _encode(trace):
    return json.dumps(trace, separators=(",", ":"), sort_keys=True, allow_nan=False)


_ENVELOPE_BYTES = len(_encode({"schema": 1, "dropped": 0, "events": []})) - 1


def _trace_bytes(event_bytes, count, dropped):
    # All permitted strings are ASCII. Include the counter and array separators.
    return _ENVELOPE_BYTES + len(str(dropped)) + event_bytes + max(0, count - 1)


def validate_trace(trace):
    """Validate and copy a bounded v1 trace. No unreviewed strings are accepted."""
    _require(type(trace) is dict and trace.keys() == {"schema", "dropped", "events"})
    _number(trace["schema"], 1, 1)
    _number(trace["dropped"])
    _require(type(trace["events"]) is list and len(trace["events"]) <= MAX_EVENTS)
    rows = []
    previous = document = revision = request = elapsed = console = event_bytes = 0
    for row in trace["events"]:
        _check_event(row)
        event_bytes += len(_encode(row))
        _require(_trace_bytes(event_bytes, len(rows) + 1, trace["dropped"]) <= MAX_TRACE_BYTES)
        _require(row["at_us"] >= previous)
        previous = row["at_us"]
        if row["kind"] != "call":
            _require(row["document"] >= document)
            if row["document"] != document:
                document = row["document"]
                revision = request = elapsed = console = 0
            if row["kind"] == "request":
                _require(row["id"] > request)
                request = row["id"]
                if row["elapsed_us"] is not None:
                    _require(row["elapsed_us"] >= elapsed)
                    elapsed = row["elapsed_us"]
            elif row["kind"] == "console":
                _require(row["id"] > console)
                console = row["id"]
            else:
                _require(row["revision"] >= revision)
                revision = row["revision"]
        rows.append(_copy_event(row))
    return {"schema": 1, "dropped": trace["dropped"], "events": rows}


def _unique(items):
    obj = dict(items)
    _require(len(items) == len(obj))
    return obj


def load_trace(raw):
    """Parse JSON bytes or text. File readers should also cap reads at MAX_TRACE_BYTES + 1."""
    try:
        _require(type(raw) in (str, bytes) and len(raw) <= MAX_TRACE_BYTES)
        if type(raw) is bytes:
            raw = raw.decode("ascii")
        _require(raw.isascii())
        return validate_trace(json.loads(raw, object_pairs_hook=_unique))
    except (ValueError, RecursionError):
        raise ValueError("Invalid DashDOM trace") from None


def _windows_usage(child):
    import ctypes as ct

    class Counters(ct.Structure):
        _fields_ = [("size", ct.c_uint32), ("faults", ct.c_uint32), ("peak", ct.c_size_t),
                    ("working_set", ct.c_size_t), ("rest", ct.c_size_t * 6)]

    kernel = ct.WinDLL("kernel32")
    handle = ct.c_void_p(int(child._handle))
    created, exited, system, user = (ct.c_uint64() for _ in range(4))
    memory = Counters(size=ct.sizeof(Counters))
    times = kernel.GetProcessTimes(handle, ct.byref(created), ct.byref(exited), ct.byref(system), ct.byref(user))
    usage = kernel.K32GetProcessMemoryInfo(handle, ct.byref(memory), ct.sizeof(memory))
    return ((system.value + user.value) // 10 if times else None, memory.working_set if usage else None)


def _usage(browser):
    """Cumulative CPU and current resident bytes of the local child, shared by all of its tabs."""
    try:
        child = browser._proc
        if child.poll() is None:
            if sys.platform == "win32":
                return _windows_usage(child)
            if sys.platform == "linux" and type(child.pid) is int:
                # Fields 14, 15 and 24 following the parenthesized process name.
                fields = Path(f"/proc/{child.pid}/stat").read_bytes().rsplit(b") ", 1)[1].split()
                ticks = int(fields[11]) + int(fields[12])
                return (ticks * 1_000_000 // os.sysconf("SC_CLK_TCK"),
                        int(fields[21]) * os.sysconf("SC_PAGE_SIZE"))
    except (AttributeError, OSError, ValueError, IndexError, TypeError, ZeroDivisionError):
        pass
    return None, None


def _diagnostic(error):
    detail = getattr(error, "diagnostic", None)
    code = detail.get("code") if type(detail) is dict else None
    if type(code) is str and code in STAGES and STAGES[code] == detail.get("stage"):
        return code
    return "unknown"


class Recorder:
    """Serialize explicit calls and observations on a single SDK tab. No polling or action retries."""

    def __init__(self, tab, *, max_events=MAX_EVENTS, sample_process=True, structure=False):
        _require(type(structure) is bool)
        self._tab = tab
        self._max_events = _number(max_events, 1, MAX_EVENTS)
        self._events = deque()
        self._dropped = self._event_bytes = 0
        self._lock = Lock()
        self._document = self._revision = self._cursor = self._last_console = 0
        self._doc_id = self._source_revision = None
        self._sample_process = sample_process
        catalog = {item["name"]: item["inputSchema"].get("properties", {}) for item in tab.browser.tools}
        self._timing = "timing" in catalog.get("dashdom_network", {})
        self._console = "console" in catalog.get("dashdom_network", {})
        self._redirects = "redirects" in catalog.get("dashdom_history", {})
        self._structure = structure and "structure" in catalog.get("dashdom_snapshot", {})
        # Anchor the relative clock for optional OTLP conversion. Keep the
        # absolute timestamp out of the saved trace and offline dashboard.
        self.origin_ns = time_ns()
        self._origin = monotonic_ns()

    def _now(self):
        return (monotonic_ns() - self._origin) // 1000

    def _append(self, row):
        _check_event(row)
        size = len(_encode(row))
        self._events.append((_copy_event(row), size))
        self._event_bytes += size
        while (len(self._events) > self._max_events or
               _trace_bytes(self._event_bytes, len(self._events), self._dropped) > MAX_TRACE_BYTES):
            _, removed = self._events.popleft()
            self._event_bytes -= removed
            self._dropped += 1

    def call(self, tool, /, **arguments):
        """Dispatch once and retain no arguments, response data or exception text."""
        with self._lock:
            label = tool if type(tool) is str and tool in TOOLS else "other"
            start = self._now()
            try:
                result = self._tab.call(tool, **arguments)
            except Exception as error:
                end = self._now()
                code = _diagnostic(error)
                self._append(dict(kind="call", tool=label, at_us=end, duration_us=end - start,
                                  ok=False, code=code, stage=STAGES[code]))
                raise
            end = self._now()
            self._append(dict(kind="call", tool=label, at_us=end, duration_us=end - start,
                              ok=True, code=None, stage=None))
            return result

    def observe(self):
        """Sample state once. Same-document deltas can be unavailable after snapshot eviction."""
        return self.observe_batch()[-1]

    def observe_batch(self):
        """Return new completions and console entries followed by the current sample."""
        with self._lock:
            call = self._tab.call
            history = call("dashdom_history", **({"redirects": True} if self._redirects else {}))
            current = history["document_id"]
            replaced = current != self._doc_id
            document = self._document + int(replaced)
            cursor = 0 if replaced else self._cursor
            changes = None
            if not replaced:
                try:
                    changes = call("dashdom_changes", since=self._source_revision)
                except Exception as error:
                    if _diagnostic(error) != "stale_reference":
                        raise
            page = call("dashdom_snapshot", **({"structure": True} if self._structure else {}))
            if changes is not None and changes["revision"] != page["revision"]:
                changes = None  # A script modified the page while it was being sampled.
            options = dict(document_id=current, after=cursor)
            if self._timing:
                options["timing"] = True
            if self._console:
                options["console"] = True
            network = call("dashdom_network", **options)
            at = self._now()
            _require(network["document_id"] == current)
            _require(cursor <= _number(network["cursor"]) and len(network["events"]) <= 64)
            observations = []
            for item in network["events"]:
                _require(cursor < _number(item["id"]) <= network["cursor"])
                cursor = item["id"]
                event = dict(kind="request", at_us=at, document=document, id=cursor,
                             resource=item["kind"], method=item["method"], status=item["status"],
                             cancelled=item["cancelled"], start_us=item.get("start_us") if self._timing else None,
                             duration_us=item.get("duration_us") if self._timing else None,
                             elapsed_us=network.get("elapsed_us") if self._timing else None)
                _check_event(event)
                observations.append(event)
            last_console = 0 if replaced else self._last_console
            console = network.get("console") if self._console else None
            if console is not None:
                _require(len(console["entries"]) <= 64)
                for item in console["entries"]:
                    if _number(item["id"], 1) <= last_console:
                        continue
                    last_console = item["id"]
                    event = dict(kind="console", at_us=at, document=document, id=last_console,
                                 level=item["level"], argc=item["argc"])
                    _check_event(event)
                    observations.append(event)
            cpu, rss = _usage(self._tab.browser) if self._sample_process else (None, None)
            revision = 1 if replaced else self._revision + int(page["revision"] != self._source_revision)
            sample = dict(kind="sample", at_us=at, document=document, revision=revision, status=page["status"],
                          history=len(history["entries"]), redirects=len(history.get("redirects", [])),
                          controls=len(page["elements"]), scheduled=network["scheduled"],
                          truncated=network["truncated"], cpu_us=cpu, rss_bytes=rss,
                          console_dropped=console["dropped"] if console is not None else None,
                          changed=len(changes["elements"]) if changes is not None else None,
                          removed=len(changes["removed"]) if changes is not None else None,
                          text_changed="text" in changes if changes is not None else None,
                          title_changed="title" in changes if changes is not None else None)
            if self._structure and "structure" in page:
                sample["structure"] = page["structure"]
            _check_event(sample)
            for event in observations:
                self._append(event)
            self._append(sample)
            self._document, self._doc_id = document, current
            self._revision, self._source_revision = revision, page["revision"]
            self._cursor = network["cursor"]
            self._last_console = last_console
            return [*observations, _copy_event(sample)]

    def trace(self):
        with self._lock:
            return validate_trace({"schema": 1, "dropped": self._dropped,
                                   "events": [row for row, _ in self._events]})

    def dumps(self):
        return _encode(self.trace())
