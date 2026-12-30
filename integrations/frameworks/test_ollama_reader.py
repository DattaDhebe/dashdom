"""Run a fake Ollama peer and a real native DashDOM reader on loopback only.

    python -B integrations/frameworks/test_ollama_reader.py path/to/dashdom
"""

import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from threading import Thread
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "clients")]
import ollama_reader as adapter
from dashdom import DashDOMError

MODEL = "local-fixture:1"
BINARY = None


def reply(content="", calls=None, **metadata):
    message = {"role": "assistant", "content": content}
    if calls is not None:
        message["tool_calls"] = calls
    return {"model": MODEL, "message": message, "done": True, "done_reason": "stop", **metadata}


def read(url, **extra):
    return {"function": {"index": 0, "name": "dashdom_read", "arguments": {"url": url, **extra}}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_body(self, data, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if status == 302:
            self.send_header("Location", self.server.other + "/redirect-target")
        self.send_header("Set-Cookie", "fixture=1")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.posts.append((self.path, self.headers, data))
        result = self.server.replies.pop(0) if self.server.replies else None
        if result == 302:
            self.send_body(b"", "application/json", 302)
        else:
            raw = result if isinstance(result, bytes) else json.dumps(result).encode()
            self.send_body(raw, "application/json; charset=utf-8")

    def do_GET(self):
        self.server.gets.append((self.path, self.headers.get("Cookie")))
        if self.path == "/redirect":
            self.send_body(b"", "text/html", 302)
            return
        self.send_body("""<meta charset=utf-8><title>Board</title><h1>Train 57 to 東京</h1>
            <script>document.title='Changed';fetch('/script')</script>
            <textarea>field</textarea><div hidden>hidden</div>""".encode(), "text/html")


@contextmanager
def fixture():
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.origin = f"http://127.0.0.1:{server.server_port}"
        server.posts, server.replies, server.gets = [], [], []
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=5)


class ReaderTests(unittest.TestCase):
    def setUp(self):
        if BINARY is None:
            self.skipTest("Provide a trusted DashDOM executable to run this integration test")
        self.site = self.enterContext(fixture())
        self.peer = self.enterContext(fixture())
        self.site.other = self.peer.origin
        self.peer.other = self.site.origin
        self.enterContext(patch.object(adapter, "_PORT", self.peer.server_port))
        self.enterContext(patch.dict(os.environ, OLLAMA_HOST=self.site.origin,
                                     NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
        self.url = self.site.origin + "/train"
        self.origins = [self.site.origin]
        self.ask = adapter.ollama_reader(model=MODEL, binary=BINARY, allow_origins=self.origins,
                                         https_only=False, allow_private_network=True)

    def tearDown(self):
        self.assertEqual(self.site.posts, [])
        self.assertEqual(self.peer.gets, [])
        self.assertEqual(self.peer.replies, [])

    def test_one_url_only_call_and_final_text(self):
        self.origins[:] = [self.peer.origin]  # Configuration is captured by the host.
        for call in [read(self.url), dict(read(self.url), type="function", id="call-1")]:
            first = reply(calls=[call])
            self.peer.replies.extend([first, reply("Train 57")])
            question = f"Which train is listed on {self.url}?"
            self.assertEqual(self.ask(question), "Train 57")
            for path, headers, body in self.peer.posts:
                self.assertEqual(path, "/api/chat")
                self.assertIsNone(headers.get("Authorization"))
                self.assertIsNone(headers.get("Cookie"))
                self.assertEqual(body["model"], MODEL)
                self.assertIs(body["stream"], False)
            (_, _, start), (_, _, finish) = self.peer.posts
            tool, = start["tools"]
            self.assertEqual(tool["type"], "function")
            self.assertEqual(tool["function"]["name"], "dashdom_read")
            schema = tool["function"]["parameters"]
            self.assertEqual(list(schema["properties"]), ["url"])
            self.assertEqual(schema["required"], ["url"])
            self.assertIs(schema["additionalProperties"], False)
            self.assertEqual(start["messages"][-1], {"role": "user", "content": question})
            self.assertNotIn("tools", finish)
            self.assertEqual(finish["messages"][:-1], [*start["messages"], first["message"]])
            result = finish["messages"][-1]
            self.assertEqual((result["role"], result["tool_name"]), ("tool", "dashdom_read"))
            self.assertEqual(result.get("tool_call_id"), call.get("id"))
            self.assertEqual(json.loads(result["content"]), {
                "url": self.url, "title": "Board", "status": 200, "text": "Train 57 to 東京",
                "next_offset": None,
            })
            self.peer.posts.clear()
        self.assertEqual(self.site.gets, [("/train", None)] * 2)

    def test_invalid_host_settings_and_inputs(self):
        for model in ("", "test:cloud", "example:2b-cloud", "http://localhost/"):
            with self.assertRaises(ValueError):
                adapter.ollama_reader(model=model, allow_origins=self.origins)
        for origins in (None, [], [self.site.origin] * 65):
            with self.assertRaises(ValueError):
                adapter.ollama_reader(model=MODEL, allow_origins=origins)
        for question in (" ", "é" * 4097):
            with self.assertRaises(ValueError):
                self.ask(question)
        self.assertEqual(self.peer.posts, [])

    def test_rejects_ambiguous_incomplete_or_oversize_requests_before_browsing(self):
        call = read(self.url)
        for value in (
            reply("No tool"), reply(calls=[call, call]), reply(calls=[read(self.url, javascript=True)]),
            reply(calls=[read(self.url, allow_origins=[self.peer.origin])]),
            reply(calls=[{"function": {"name": "dashdom_click", "arguments": {"url": self.url}}}]),
            reply(calls=[call], done=False), reply(calls=[call], done_reason="length"),
            reply(calls=[call], model="other"), reply(calls=[call], remote_model="outside"),
            reply(calls=[call], remote_host="outside"), b'{"message":{},"message":{}}', b'not json',
            json.dumps(reply(calls=[call])).encode() + b" " * 65536, 302,
        ):
            self.peer.replies.append(value)
            with self.assertRaises(adapter.OllamaError):
                self.ask(self.url)
            self.assertEqual(len(self.peer.posts), 1)
            self.peer.posts.clear()
        self.assertEqual(self.site.gets, [])

    def test_native_origin_policy_applies_on_direct_and_redirected_reads(self):
        for url in (self.peer.origin + "/outside", self.site.origin + "/redirect"):
            self.peer.replies.append(reply(calls=[read(url)]))
            with self.assertRaises(DashDOMError) as error:
                self.ask(url)
            self.assertEqual(error.exception.diagnostic["code"], "policy")
        self.assertEqual(len(self.peer.posts), 2)
        self.assertEqual(self.site.gets, [("/redirect", None)])

    def test_a_second_tool_call_is_never_executed(self):
        self.peer.replies.extend([reply(calls=[read(self.url)]), reply(calls=[read(self.url)])])
        with self.assertRaises(adapter.OllamaError):
            self.ask(self.url)
        self.assertEqual(len(self.peer.posts), 2)
        self.assertEqual(self.site.gets, [("/train", None)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    BINARY = args.binary.resolve(strict=True)
    unittest.main(argv=[sys.argv[0]], verbosity=2)
