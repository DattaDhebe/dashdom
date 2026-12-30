"""Local OTLP conversion checks. No browser or telemetry provider required."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from otel import export_trace
from recorder import Recorder, validate_trace

ORIGIN = 1_765_432_100_123_456_789


def trace(*events):
    return {"schema": 1, "events": list(events), "dropped": 0}


def call(at_us=7, duration_us=3):
    return dict(kind="call", at_us=at_us, tool="dashdom_click", duration_us=duration_us,
                ok=True, code=None, stage=None)


def scope_spans(payload):
    resource, = payload["resourceSpans"]
    scope, = resource["scopeSpans"]
    return scope


class ExportTests(unittest.TestCase):
    def test_host_clock_and_sanitized_diagnostics_from_recorder(self):
        error = RuntimeError("private-message")
        error.diagnostic = {"code": "timeout", "stage": "wait", "detail": "private-detail"}
        tab = SimpleNamespace(browser=SimpleNamespace(tools=[]),
                              call=Mock(side_effect=[None, "private-reply", error]))
        recorder = Recorder(tab, max_events=2)
        with patch.object(recorder, "_now", side_effect=[1, 2, 3, 11, 13, 24]):
            recorder.call("dashdom_text")
            recorder.call("dashdom_navigate", url="private-url")
            with self.assertRaises(RuntimeError):
                recorder.call("private-tool")

        serialized = json.dumps(export_trace(recorder.trace(), ORIGIN))
        self.assertNotIn("private", serialized)
        group = scope_spans(json.loads(serialized))
        self.assertEqual(group["scope"]["attributes"], [
            {"key": "dashdom.recorder.dropped_events", "value": {"intValue": "1"}},
        ])
        success, failure = group["spans"]
        self.assertEqual([success["name"], failure["name"]], ["dashdom_navigate", "other"])
        self.assertEqual(success["status"], {"code": 1})
        self.assertEqual(failure["status"], {"code": 2})
        self.assertEqual(failure["attributes"], [
            {"key": "error.type", "value": {"stringValue": "timeout"}},
            {"key": "dashdom.error.stage", "value": {"stringValue": "wait"}},
        ])
        for span, start_us, end_us in [(success, 3, 11), (failure, 13, 24)]:
            self.assertEqual(span["kind"], 3)
            self.assertNotIn("parentSpanId", span)
            self.assertEqual(span["startTimeUnixNano"], str(ORIGIN + start_us * 1000))
            self.assertEqual(span["endTimeUnixNano"], str(ORIGIN + end_us * 1000))
            for field, width in (("traceId", 32), ("spanId", 16)):
                self.assertRegex(span[field], rf"^[0-9a-f]{{{width}}}$")
                self.assertNotEqual(int(span[field], 16), 0)
                self.assertNotEqual(success[field], failure[field])

    def test_observations_do_not_produce_spans_or_supply_host_timing(self):
        observations = [
            dict(kind="request", at_us=4, document=1, id=1, resource="Fetch", method="GET",
                 status=200, cancelled=False, start_us=50, duration_us=500, elapsed_us=600),
            dict(kind="console", at_us=4, document=1, id=1, level="warn", argc=3),
        ]
        self.assertEqual(export_trace(trace(*observations), ORIGIN), {"resourceSpans": []})
        data = validate_trace(trace(*observations, call(5, 0)))
        span, = scope_spans(export_trace(data, ORIGIN))["spans"]
        self.assertEqual(span["startTimeUnixNano"], str(ORIGIN + 5000))
        self.assertEqual(span["endTimeUnixNano"], span["startTimeUnixNano"])

    def test_rejects_invalid_rows_and_unrepresentable_time(self):
        limit = (1 << 64) - 1
        for origin in (True, -1, 1.0, "0", limit + 1, limit - 6999):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                export_trace(trace(call()), origin)
        span, = scope_spans(export_trace(trace(call()), limit - 7000))["spans"]
        self.assertEqual(span["endTimeUnixNano"], str(limit))
        for event in (call(2, 3), dict(call(), url="private"), dict(call(), tool="private"),
                      dict(kind="console", at_us=0, document=1, id=1, level="warn", argc=1, text="private")):
            with self.subTest(event=event), self.assertRaises(ValueError):
                export_trace(trace(event), ORIGIN)

    def test_retries_invalid_ids_with_a_bound(self):
        ids = ["00" * 16, "ab" * 16, "cd" * 8, "ab" * 16, "ef" * 16, "cd" * 8, "12" * 8]
        with patch("otel.secrets.token_hex", side_effect=ids):
            first, second = scope_spans(export_trace(trace(call(), call()), ORIGIN))["spans"]
        self.assertEqual((first["traceId"], second["traceId"]), ("ab" * 16, "ef" * 16))
        self.assertEqual((first["spanId"], second["spanId"]), ("cd" * 8, "12" * 8))
        with patch("otel.secrets.token_hex", side_effect=lambda size: "00" * size):
            with self.assertRaises(RuntimeError):
                export_trace(trace(call()), ORIGIN)


if __name__ == "__main__":
    unittest.main()
