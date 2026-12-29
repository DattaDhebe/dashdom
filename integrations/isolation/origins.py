"""Translate trusted broker launch settings to exact native origin restrictions."""
import re
from urllib.parse import urlsplit

MAX_ORIGINS = 64
MAX_ORIGIN_BYTES = 1024
MAX_ARGUMENT_BYTES = 16384


def origin_arguments(origins):
    """Bound the process arguments. The native URL policy is the final parser."""
    if origins is None:
        return []
    if not isinstance(origins, (list, tuple)) or not 1 <= len(origins) <= MAX_ORIGINS:
        raise ValueError("Expected 1 to 64 configured origins")
    result = []
    try:
        for value in origins:
            if (not isinstance(value, str) or len(value.encode()) > MAX_ORIGIN_BYTES
                    or not re.fullmatch(r"https?://[^/?#@*%,\\\s\x00-\x20\x7f]+/?", value, re.IGNORECASE)):
                raise ValueError
            parts = urlsplit(value)
            if not parts.hostname or parts.netloc.endswith(":") or parts.port == 0:
                raise ValueError
            result.append("--allow-origin=" + value)
        if sum(len(item.encode()) + 1 for item in result) > MAX_ARGUMENT_BYTES:
            raise ValueError
    except (ValueError, UnicodeError):
        raise ValueError("Expected an HTTP(S) origin without credentials, path, query or fragment") from None
    return result


def site_workers(entries):
    """Return the operator's fixed session mapping. Requests cannot add sites."""
    if entries is None:
        return None
    if not isinstance(entries, (list, tuple)) or not 1 <= len(entries) <= 32:
        raise ValueError("Expected 1 to 32 site assignments")
    result = {}
    for entry in entries:
        if not isinstance(entry, str):
            raise ValueError("Invalid site assignment")
        name, sep, origin = entry.partition("=")
        if not sep or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name) or name in result:
            raise ValueError("Expected distinct SESSION=ORIGIN site assignments")
        origin_arguments([origin])
        result[name] = origin
    return result
