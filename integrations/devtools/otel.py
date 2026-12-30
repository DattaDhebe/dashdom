"""Offline OTLP JSON for explicit MCP client calls recorded by DashDOM."""

import secrets

if __package__:
    from .recorder import validate_trace
else:
    from recorder import validate_trace


_MAX_TIMESTAMP = (1 << 64) - 1
_CLIENT = 3
_OK = 1
_ERROR = 2


def _new_id(size, used):
    for _ in range(8):
        value = secrets.token_hex(size)
        if value != "00" * size and value not in used:
            used.add(value)
            return value
    raise RuntimeError("Unable to generate a unique nonzero OTLP identifier")


def _string(key, value):
    return {"key": key, "value": {"stringValue": value}}


def export_trace(trace: dict, origin_ns: int) -> dict:
    """Return an OTLP ExportTraceServiceRequest ready for json.dumps.

    Supply Unix nanoseconds at recorder startup. Each call is an independent
    root span with fresh IDs because the recorder has no parent trace context.
    Only calls have host-clock intervals. Keep zero microsecond measurements
    and skip observations, including requests timed on the document clock.
    """
    if type(origin_ns) is not int or not 0 <= origin_ns <= _MAX_TIMESTAMP:
        raise ValueError("origin_ns must be an unsigned 64-bit Unix nanosecond timestamp")
    trace = validate_trace(trace)
    spans = []
    used = set()
    for event in trace["events"]:
        if event["kind"] != "call":
            continue
        end = origin_ns + event["at_us"] * 1000
        if end > _MAX_TIMESTAMP:
            raise ValueError("Call timestamp exceeds the OTLP fixed64 range")
        start = end - event["duration_us"] * 1000
        span = {
            "traceId": _new_id(16, used),
            "spanId": _new_id(8, used),
            "name": event["tool"],
            "kind": _CLIENT,
            "startTimeUnixNano": str(start),
            "endTimeUnixNano": str(end),
            "status": {"code": _OK if event["ok"] else _ERROR},
        }
        if not event["ok"]:
            span["attributes"] = [
                _string("error.type", event["code"]),
                _string("dashdom.error.stage", event["stage"]),
            ]
        spans.append(span)

    if not spans:
        return {"resourceSpans": []}
    # Dropped rows can include any event type, including non-call observations.
    scope = {
        "name": "dashdom.recorder",
        "attributes": [{"key": "dashdom.recorder.dropped_events",
                        "value": {"intValue": str(trace["dropped"])}}],
    }
    return {"resourceSpans": [{
        "resource": {"attributes": [_string("service.name", "dashdom")]},
        "scopeSpans": [{"scope": scope, "spans": spans}],
    }]}
