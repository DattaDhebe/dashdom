"""Record named static reads and replay them through the local DashDOM SDK."""
import json
import os
import re
from urllib.parse import urlsplit

from dashdom import DashDOMError, read_page

__all__ = ["ReadWorkflow", "PlanError"]
MAX_PLAN_BYTES = 8192
MAX_STEPS = 8
ALIAS = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def _encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _error(code, step=None):
    detail = {"code": code}
    if step is not None:
        detail["step"] = step
    return {"ok": False, "error": detail}


class PlanError(ValueError):
    def __init__(self, code, step=None):
        self.diagnostic = _error(code, step)
        super().__init__(code)


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise PlanError("duplicate_key")
    return data


def _decode(raw):
    if type(raw) not in (str, bytes):
        raise PlanError("invalid_json")
    try:
        if len(raw) > MAX_PLAN_BYTES:
            raise PlanError("plan_too_large")
        if type(raw) is bytes:
            raw = raw.decode("utf-8")
        elif len(raw.encode()) > MAX_PLAN_BYTES:
            raise PlanError("plan_too_large")
        return json.loads(raw, object_pairs_hook=_unique)
    except PlanError:
        raise
    except (ValueError, RecursionError):
        raise PlanError("invalid_json") from None


def _bindings(data, size):
    if type(data) is not dict or len(data) > 64:
        raise ValueError("Expected up to 64 host bindings")
    result = {}
    for alias, value in data.items():
        if (type(alias) is not str or not ALIAS.fullmatch(alias) or type(value) is not str
                or not value.strip() or len(value) > size or len(value.encode()) > size):
            raise ValueError("Invalid host binding")
        result[alias] = value
    return result


def _origin(value, https_only, exact=False):
    # Conservative host configuration check. The native policy is authoritative
    # for canonicalization, addresses, redirects and every actual request.
    try:
        if (type(value) is not str or not value.isprintable() or "\\" in value
                or value != value.strip() or (exact and len(value.encode()) > 2048)):
            raise ValueError
        url = urlsplit(value)
        if (not url.hostname or url.username is not None or url.port == 0
                or url.scheme not in (("https",) if https_only else ("http", "https"))
                or url.netloc.endswith(":") or re.search(r"[\s*%,]", url.netloc)
                or (exact and (url.path not in ("", "/") or "?" in value or "#" in value))):
            raise ValueError
        return url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80)
    except ValueError:
        raise ValueError("Invalid host URL or origin policy") from None


def _integer(low, high):
    return {"type": "integer", "minimum": low, "maximum": high}


class ReadWorkflow:
    """Keep all resource values, network permissions and executable paths host-side."""

    def __init__(self, resources, *, allow_origins, selectors=None, queries=None, binary=None,
                 https_only=True, allow_private_network=False, max_response_bytes=65536):
        if (type(https_only) is not bool or type(allow_private_network) is not bool
                or not isinstance(allow_origins, (list, tuple)) or not 1 <= len(allow_origins) <= 64):
            raise ValueError("Expected a network policy and 1 to 64 exact origins")
        if type(max_response_bytes) is not int or not 256 <= max_response_bytes <= 262144:
            raise ValueError("Expected a response budget of 256 to 262144 bytes")
        if binary is not None:
            binary = os.fspath(binary)
            if not isinstance(binary, str) or not binary or "\x00" in binary:
                raise ValueError("Expected a trusted executable path")
        self._budget = max_response_bytes
        self._resources = _bindings(resources, 8192)
        self._selectors = _bindings({} if selectors is None else selectors, 1024)
        self._queries = _bindings({} if queries is None else queries, 1024)
        origins = tuple(allow_origins)
        allowed = {_origin(item, https_only, exact=True) for item in origins}
        if not self._resources or any(_origin(url, https_only) not in allowed for url in self._resources.values()):
            raise ValueError("Expected resources on permitted origins")
        self._options = dict(binary=binary, allow_origins=origins, https_only=https_only,
                             allow_private_network=allow_private_network)

    def _step_schema(self, mode):
        properties = {
            "id": _integer(1, 65535), "slot": {"enum": sorted(self._resources)},
            "format": {"enum": [mode]}, "offset": _integer(0, 100000),
            "limit": _integer(1, 4000 if mode == "page" else 20),
        }
        required = ["id", "slot"]
        if mode == "page":
            if self._selectors:
                properties["selector"] = {"enum": sorted(self._selectors)}
            if self._queries:
                properties["query"] = {"enum": sorted(self._queries)}
        else:
            required.append("format")
            if mode == "table":
                properties["index"] = _integer(0, 31)
        return {"type": "object", "required": required, "additionalProperties": False, "properties": properties}

    def schema(self):
        """Return JSON Schema containing only public choices. Also call validate before use."""
        return {
            "type": "object", "required": ["version", "steps"], "additionalProperties": False,
            "properties": {
                "version": {"type": "integer", "const": 1},
                "steps": {"type": "array", "minItems": 1, "maxItems": MAX_STEPS,
                          "items": {"oneOf": [self._step_schema(mode) for mode in ("page", "article", "table")]}},
            },
        }

    def _parse(self, raw):
        plan = _decode(raw)
        if (type(plan) is not dict or plan.keys() != {"version", "steps"}
                or type(plan["version"]) is not int or plan["version"] != 1
                or type(plan["steps"]) is not list or not 1 <= len(plan["steps"]) <= MAX_STEPS):
            raise PlanError("invalid_plan")
        seen = set()
        for number, step in enumerate(plan["steps"], 1):
            if type(step) is not dict or step.get("format", "page") not in ("page", "article", "table"):
                raise PlanError("invalid_step", number)
            mode = step.setdefault("format", "page")
            schema = self._step_schema(mode)
            rules = schema["properties"]
            if step.keys() - rules.keys() or not set(schema["required"]).issubset(step):
                raise PlanError("invalid_step", number)
            for key, value in step.items():
                rule = rules[key]
                if "enum" in rule:
                    valid = value in rule["enum"]
                else:
                    valid = type(value) is int and rule["minimum"] <= value <= rule["maximum"]
                if not valid:
                    raise PlanError("invalid_step", number)
            if step["id"] in seen:
                raise PlanError("duplicate_id", number)
            seen.add(step["id"])
            step.setdefault("offset", 0)
            step.setdefault("limit", 4000 if mode == "page" else 10)
            if mode == "table":
                step.setdefault("index", 0)
            if "query" in step and len(" ".join(self._queries[step["query"]].split())) > step["limit"]:
                raise PlanError("invalid_step", number)
        return plan

    def validate(self, raw):
        """Check every step without starting a process or fetching a resource."""
        try:
            return {"ok": True, "steps": len(self._parse(raw)["steps"])}
        except PlanError as error:
            return error.diagnostic

    def record(self, raw):
        """Return canonical plan JSON for review or storage. No page results are included."""
        return _encode(self._parse(raw))

    def replay(self, raw):
        """Return compact JSON. Stop at the first failure and discard any earlier page data."""
        try:
            steps = self._parse(raw)["steps"]
        except PlanError as error:
            return _encode(error.diagnostic)
        results = []
        remaining = self._budget - len('{"ok":true,"results":[]}')
        for number, step in enumerate(steps, 1):
            fields = dict(step)
            identifier = fields.pop("id")
            url = self._resources[fields.pop("slot")]
            for name, bindings in (("selector", self._selectors), ("query", self._queries)):
                if name in fields:
                    fields[name] = bindings[fields[name]]
            try:
                page = read_page(url, **self._options, **fields)
                if type(page.get("status")) is not int or not 200 <= page["status"] < 300:
                    return _encode(_error("http_status", number))
                result = _encode({"id": identifier, "data": page})
                remaining -= len(result.encode()) + (1 if results else 0)
            except DashDOMError as error:
                detail = error.diagnostic
                code = detail.get("code") if type(detail) is dict else None
                if code not in ("policy", "timeout", "limit", "selector", "url", "dns", "http", "redirect"):
                    code = "read_failed"
                return _encode(_error(code, number))
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
                return _encode(_error("read_failed", number))
            if remaining < 0:
                return _encode(_error("response_too_large", number))
            results.append(result)
        return '{"ok":true,"results":[' + ",".join(results) + "]}"
