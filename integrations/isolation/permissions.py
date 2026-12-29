"""Opt-in tool-name decisions for one local, serial MCP broker connection."""

import json
import re
import sys


MAX_NAMES = 64
MAX_NAME_LENGTH = 64
MAX_AUDIT_RECORDS = 1024
MAX_AUDIT_LINE = 128
_NAME = re.compile(r"dashdom_[a-z][a-z0-9]*(?:_[a-z0-9]+)*")


def parse_allowlist(allow):
    """Parse one operator-provided CSV value. Only omission selects the full catalog."""
    if allow is None:
        return None
    if type(allow) is not str or len(allow) > (MAX_NAME_LENGTH + 1) * MAX_NAMES - 1:
        raise ValueError("Invalid tool allowlist")
    names = allow.split(",")
    if (len(names) > MAX_NAMES or len(set(names)) != len(names)
            or any(len(name) > MAX_NAME_LENGTH or not _NAME.fullmatch(name) for name in names)):
        raise ValueError("Expected unique, comma-separated DashDOM tool names")
    return frozenset(names)


class ToolPolicy:
    """Bind the permitted names once, after applying any worker-mode restrictions."""

    def __init__(self, allow=None, *, audit=False, stream=None):
        self._requested = parse_allowlist(allow)
        self._listed = None
        if type(audit) is not bool:
            raise ValueError("Expected a boolean audit option")
        self._stream = (sys.stderr if stream is None else stream) if audit else None
        self._remaining = MAX_AUDIT_RECORDS

    def bind(self, tools):
        """Return the tools/list entries in worker order, preserving their schemas."""
        if self._listed is not None:
            raise ValueError("Tool catalog already initialized")
        if not isinstance(tools, (list, tuple)):
            raise ValueError("Invalid tool catalog")
        visible, names = [], set()
        for tool in tools:
            if not isinstance(tool, dict) or type(tool.get("name")) is not str or not tool["name"]:
                raise ValueError("Invalid tool catalog")
            name = tool["name"]
            if self._requested is not None:
                if name not in self._requested:
                    continue
                if name in names:
                    raise ValueError("Ambiguous allowed tool in catalog")
            names.add(name)
            visible.append(dict(tool))
        if self._requested is not None and names != self._requested:
            raise ValueError("An allowed tool is unavailable in this worker mode")
        self._listed = frozenset(names)
        return visible

    def allows(self, name):
        """Check a tools/call name before looking up a tab or creating a worker."""
        allowed = type(name) is str and self._listed is not None and name in self._listed
        if self._stream is not None and self._remaining:
            self._remaining -= 1
            event = {"event": "tools/call", "decision": "allow" if allowed else "deny"}
            # Only explicitly configured names confirmed by the local catalog
            # can appear here. No request, argument or response is accepted.
            if allowed and self._requested is not None:
                event["tool"] = name
            line = json.dumps(event, separators=(",", ":")) + "\n"
            if len(line) <= MAX_AUDIT_LINE:
                try:
                    if self._stream.write(line) != len(line):
                        self._remaining = 0
                    self._stream.flush()
                except Exception:
                    # A closed or broken diagnostic stream cannot change a
                    # decision, trigger a retry or publish its exception text.
                    self._remaining = 0
        return allowed
