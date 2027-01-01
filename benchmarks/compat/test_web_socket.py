"""Test the local WebSocket protocol and report without sockets or browser processes."""
from contextlib import nullcontext
from email.message import Message
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import web_socket as ws


HOST = "127.0.0.1:43123"
ORIGIN = "http://" + HOST
ANSWER = [json.dumps(list(ws.EXPECTED.values()))]


def headers():
    result = Message()
    result["Host"] = HOST
    result["Origin"] = ORIGIN
    result["Connection"] = "keep-alive, Upgrade"
    result["Upgrade"] = "WebSocket"
    result["Sec-WebSocket-Version"] = "13"
    result["Sec-WebSocket-Key"] = "dGhlIHNhbXBsZSBub25jZQ=="
    return result


def masked(opcode, data):
    mask = bytes.fromhex("01020304")
    encoded = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
    return bytes((0x80 | opcode, 0x80 | len(data))) + mask + encoded


QUERIES = masked(1, b"board") + masked(1, b"next")


class WebSocketFixture(unittest.TestCase):
    def test_saved_pair_checks_the_same_wire_exchange_and_reference_versions(self):
        directory = Path(__file__).resolve().parents[2] / "docs/results/web-api"
        baseline = json.loads((directory / "worker-after.json").read_bytes())["dashdom_sha256"]
        self.check_pair(directory, baseline)

    def test_on_demand_socket_keeps_full_wire_exchange(self):
        directory = Path(__file__).resolve().parents[2] / "docs/results/on-demand-apis"
        baseline = json.loads((directory / "indexed-before.json").read_bytes())["dashdom_sha256"]
        self.check_pair(directory, baseline, already_passed=True)

    def check_pair(self, directory, baseline, already_passed=False):
        packed = b"\0".join((ws.HTML, ws.TARGET.encode(), json.dumps(ws.EXCHANGES).encode(), ws.CLOSE))
        versions = {}
        for phase in ("before", "after"):
            report = json.loads((directory / f"socket-{phase}.json").read_bytes())
            self.assertEqual(report["format"], "dashdom-local-web-socket-v1")
            self.assertEqual(report["fixture_sha256"], hashlib.sha256(packed).hexdigest())
            self.assertEqual(report["public_corpus_credit"], 0)
            self.assertEqual(report["expected"], ws.EXPECTED)
            self.assertRegex(report["dashdom_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(report["dashdom_sha256"] == baseline, phase == "before")
            self.assertIs(report["verified_by_all"], already_passed or phase == "after")
            self.assertEqual(set(report["engines"]), {"dashdom", "chrome", "edge", "firefox"})
            for name, row in report["engines"].items():
                self.assertTrue(row["version"])
                if name != "dashdom":
                    self.assertEqual(versions.setdefault(name, row["version"]), row["version"])
                passed = already_passed or name != "dashdom" or phase == "after"
                self.assertIs(row["passed"], passed)
                self.assertEqual(row["control"], dict(requests=[ws.PAGE], failed=[]))
                self.assertEqual(row["scripted"], dict(
                    requests=[ws.PAGE, ws.ROOM] if passed else [ws.PAGE],
                    failed=[] if passed else ["requests"], handshake=passed, close_ack=passed))

    def test_handshake_requires_the_exact_origin_and_anonymous_upgrade(self):
        self.assertEqual(ws.accept_key(headers(), ORIGIN), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        for name, value in [("Origin", None), ("Origin", ORIGIN + "0"), ("Host", HOST + "0"),
                            ("Connection", "keep-alive"), ("Upgrade", "http"), ("Cookie", "private"),
                            ("Sec-WebSocket-Key", "YQ=="), ("Sec-WebSocket-Version", "12")]:
            invalid = headers()
            del invalid[name]
            if value:
                invalid[name] = value
            with self.assertRaises(ValueError):
                ws.accept_key(invalid, ORIGIN)
        duplicate = headers()
        duplicate["Origin"] = ORIGIN
        with self.assertRaises(ValueError):
            ws.accept_key(duplicate, ORIGIN)

    def test_full_http_handler_using_memory_only(self):
        def get(handler, path, wire=b""):
            client, sink = Mock(), BytesIO()
            client.sendall.side_effect = sink.write
            client.makefile.return_value = BytesIO(f"GET {path} HTTP/1.1\r\n".encode() + wire)
            handler(client, ("127.0.0.1", 12345), server)
            return sink.getvalue()

        with patch.object(ws, "ThreadingHTTPServer") as factory, patch.object(ws.threading, "Thread"):
            server = factory.return_value.__enter__.return_value
            server.server_port = 43123
            with ws.fixture(True) as (origin, trace):
                self.assertEqual(origin, ORIGIN)
                handler = factory.call_args.args[1]
                self.assertTrue(get(handler, ws.PAGE, b"\r\n").endswith(ws.HTML))
                upgrade = "".join(f"{k}: {v}\r\n" for k, v in headers().items()).encode() + b"\r\n"
                response = get(handler, ws.TARGET, upgrade + QUERIES + masked(8, ws.CLOSE))
                head, body = response.split(b"\r\n\r\n", 1)
                self.assertTrue(head.startswith(b"HTTP/1.1 101 "))
                self.assertIn(b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=", head)
                replies = b""
                for value in ("Café Central 08:12", "東京 08:47"):
                    payload = value.encode()
                    replies += bytes((0x81, len(payload))) + payload
                self.assertEqual(body, replies + b"\x88\x0a\x03\xe8complete")
                self.assertTrue(trace.done.is_set())
                self.assertEqual(ws.compare(True, ANSWER, trace), [])

    def test_rejects_malformed_out_of_order_and_missing_close(self):
        for wire in (b"", b"\x81\x05board", b"\x81\xfe", masked(1, b"board")[:-1],
                     masked(2, b"board"), masked(1, b"next"), QUERIES,
                     QUERIES + masked(1, b"extra"), QUERIES + masked(8, b"\x03\xe9")):
            with self.assertRaises(ValueError):
                ws.exchange(BytesIO(wire), BytesIO())
        for payload in (b"", ws.CLOSE[:2], ws.CLOSE):
            ws.exchange(BytesIO(QUERIES + masked(8, payload)), BytesIO())

    def test_static_control_and_sanitized_paths(self):
        control = ws.Trace(False)
        self.assertTrue(control.accept("GET", ws.PAGE))
        self.assertEqual(ws.compare(False, ["pending"], control), [])
        self.assertEqual(ws.compare(False, ANSWER, control), ["control"])
        self.assertFalse(control.accept("GET", ws.TARGET))
        self.assertEqual(ws.compare(False, ["pending"], control), ["requests"])
        for method, path in [("POST", ws.TARGET), ("GET", "/room?private=field"), ("GET", ws.PAGE)]:
            trace = ws.Trace(True)
            self.assertTrue(trace.accept("GET", ws.PAGE))
            self.assertFalse(trace.accept(method, path))
            self.assertFalse(trace.accept("GET", ws.TARGET))
            self.assertNotIn("?", json.dumps(trace.requests))
            self.assertEqual(ws.compare(True, ANSWER, trace), ["requests"])

    def test_every_observation_requires_the_complete_exchange(self):
        trace = ws.Trace(True)
        self.assertTrue(trace.accept("GET", ws.PAGE))
        self.assertTrue(trace.accept("GET", ws.TARGET))
        self.assertEqual(ws.compare(True, ANSWER, trace), ["handshake"])
        trace.handshake = True
        self.assertEqual(ws.compare(True, ANSWER, trace), ["exchange"])
        trace.acknowledged = True
        for texts in ([], ANSWER * 2, ["pending"], ["[]"], ["{}"], ["null"], ["x" * 1025]):
            self.assertEqual(ws.compare(True, texts, trace), ["output"])
        for i, key in enumerate(ws.EXPECTED):
            values = json.loads(ANSWER[0])
            values[i] = False if key == "connecting" else None
            self.assertEqual(ws.compare(True, [json.dumps(values)], trace), [key])
        self.assertFalse(trace.accept("GET", ws.TARGET))
        self.assertEqual(ws.compare(True, ANSWER, trace), ["requests"])

    def test_wait_for_ack_and_report_only_portable_results(self):
        def fixture(enabled):
            trace = ws.Trace(enabled)
            trace.accept("GET", ws.PAGE)
            if enabled:
                trace.accept("GET", ws.TARGET)
                trace.handshake = True
                trace.done = Mock()
                trace.done.wait.side_effect = lambda _: setattr(trace, "acknowledged", True)
            return nullcontext((ORIGIN, trace))

        def read(_, origin, enabled):
            self.assertEqual(origin, ORIGIN)
            return ANSWER if enabled else ["pending"]

        binary = Path(__file__)
        adapter = SimpleNamespace(version="1.0", executable=binary, browser=None)
        with patch.object(ws, "engines", return_value={"dashdom": adapter, "chrome": adapter}), \
                patch.object(ws, "fixture", side_effect=fixture), \
                patch.object(ws, "reference", side_effect=read), patch.object(ws, "native", side_effect=read):
            report = ws.run(SimpleNamespace(dashdom=binary))
        self.assertEqual(report["format"], "dashdom-local-web-socket-v1")
        self.assertEqual(report["public_corpus_credit"], 0)
        self.assertTrue(report["verified_by_all"])
        self.assertEqual(report["dashdom_sha256"], hashlib.sha256(binary.read_bytes()).hexdigest())
        self.assertEqual(report["expected"], ws.EXPECTED)
        for row in report["engines"].values():
            self.assertEqual(row["control"], dict(failed=[], requests=[ws.PAGE]))
            self.assertEqual(row["scripted"], dict(failed=[], requests=[ws.PAGE, ws.ROOM],
                                                   handshake=True, close_ack=True))
        for token in (HOST, "topic=", headers()["Sec-WebSocket-Key"]):
            self.assertNotIn(token, json.dumps(report))


if __name__ == "__main__":
    unittest.main()
