"""Offline worker tests. Optional native check uses the reserved .invalid suffix."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic
import unittest
from unittest.mock import Mock, patch

if __package__:
    from . import worker
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import worker


FAILED = (0, b'{"ok":false}\n')
NATIVE = None
PAGE = dict(title="東京", text="Café\n駅", status=200, limited=["links"],
            url="https://example.org/private", links=[{"href": "private"}], revision=12)


def line(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


def replies(page=PAGE, *, name="dashdom_read", error=False):
    schema = dict(type="object", additionalProperties=False, required=["url"],
                  properties={k: {} for k in "url format index selector language query offset limit".split()})
    tool = dict(name=name, inputSchema=schema, annotations=dict(readOnlyHint=True, destructiveHint=False))
    results = [dict(protocolVersion="2025-11-25", serverInfo={"name": "dashdom-reader"}),
               dict(tools=[tool]), dict(structuredContent=page, isError=error)]
    return b"".join(line(dict(jsonrpc="2.0", id=i, result=result)) for i, result in enumerate(results, 1))


def child(output, status=0):
    frames = []

    class Capture(BytesIO):
        def write(self, raw):
            frames.append(json.loads(raw))
            return super().write(raw)

    proc = Mock(stdout=BytesIO(output), stdin=Capture(), returncode=None, frames=frames)
    proc.poll.side_effect = lambda: proc.returncode
    proc.kill.side_effect = lambda: setattr(proc, "returncode", -9)

    def wait(timeout):
        if proc.returncode is None:
            proc.returncode = status
        return proc.returncode

    proc.wait.side_effect = wait
    return proc


class WorkerTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = base / "worker config.json"
        self.host = dict(workspace="team", revision="run1", resources={
            "other": "https://other.example.org/別", "guide": "https://EXAMPLE.org:443/start"})
        self.config.write_bytes(line(self.host))
        self.claim = dict(workspace="team", revision="run1", slot="guide", timeout_ms=10000,
                          binding=worker.binding(**self.host))
        self.args = ["--config", str(self.config), "--binary", sys.executable]

    def run_worker(self, raw=None):
        sink = BytesIO()
        status = worker.main(self.args, BytesIO(line(self.claim) if raw is None else raw), sink)
        return status, sink.getvalue()

    def test_exact_binding_and_canonical_origins(self):
        canonical = ('{"resources":{"guide":"https://EXAMPLE.org:443/start","other":"https://other.example.org/別"},'
                     '"revision":"run1","workspace":"team"}')
        self.assertEqual(self.claim["binding"], sha256(canonical.encode()).hexdigest())
        self.assertEqual(worker.origins(self.host["resources"]),
                         dict(guide="https://example.org", other="https://other.example.org"))
        self.assertEqual(worker.origins({"slot": "https://EXAMPLE.org:9443/one"}),
                         {"slot": "https://example.org:9443"})
        for workspace, revision in [("BAD", "run1"), ("team", "v.1"), ("team", "v" * 65)]:
            with self.assertRaises(ValueError):
                worker.binding(workspace, revision, self.host["resources"])
        for mapping in [{}, {"BAD": "https://example.org"}, {"guide": None},
                        {f"slot{i}": "https://example.org" for i in range(65)}]:
            with self.assertRaises(ValueError):
                worker.origins(mapping)
        for url in ("http://example.org", "https://example.org:0", "https://user@example.org",
                    "https://example.org/?", "https://example.org/#", "https://127.0.0.1/",
                    "https://[::1]", "https://*.example.org", "https://example.org/bad%XX",
                    "https://example.org/a\nb", "https://example.org/" + "a" * 8192):
            with self.subTest(url=url), self.assertRaises(ValueError):
                worker.origins({"guide": url})

    def test_invalid_requests_and_mapping_drift_never_launch(self):
        valid = line(self.claim)
        malformed = [b"", valid[:-1], valid + valid, valid + b"extra", b" " * 1024 + valid,
                     b"\xff\n", valid.replace(b'"slot":', b'"slot":"guide","slot":')]
        malformed.extend(line(dict(self.claim, **changes)) for changes in (
            dict(timeout_ms=True), dict(timeout_ms=999), dict(timeout_ms=30001),
            dict(binding="0" * 64), dict(workspace="different"), dict(revision="other"),
            dict(slot="missing"), dict(url="https://other.example.org"), dict(javascript=True)))
        with patch.object(worker, "Popen") as launch:
            for raw in malformed:
                self.assertEqual(self.run_worker(raw), FAILED)
            for raw in (line(dict(self.host, timeout_ms=1000)),
                        line(self.host).replace(b'"team"', b'"team","workspace":"team"')):
                self.config.write_bytes(raw)
                self.assertEqual(self.run_worker(), FAILED)
            self.host["resources"]["other"] += "/changed"
            self.config.write_bytes(line(self.host))
            self.assertEqual(self.run_worker(), FAILED)
            launch.assert_not_called()

    def test_one_fresh_static_call_and_only_projected_fields(self):
        proc = child(replies())
        with patch.object(worker, "Popen", return_value=proc) as launch:
            status, raw = self.run_worker()
        launch.assert_called_once_with([sys.executable, "--https-only", "--allow-origin", "https://example.org",
                                        "mcp", "--access", "reader"], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False, close_fds=True)
        self.assertEqual([entry["method"] for entry in proc.frames],
                         ["initialize", "notifications/initialized", "tools/list", "tools/call"])
        self.assertEqual(proc.frames[-1]["params"], dict(name="dashdom_read", arguments=dict(
            url=self.host["resources"]["guide"], format="page", offset=0, limit=4000)))
        self.assertEqual(status, 0)
        self.assertTrue(proc.stdin.closed and proc.stdout.closed)
        self.assertEqual(raw.count(b"\n"), 1)
        self.assertIn("東京".encode(), raw)
        self.assertNotIn(b"private", raw)
        self.assertEqual(json.loads(raw), dict(ok=True, results=[dict(id=1, data=dict(
            title=PAGE["title"], text=PAGE["text"], status=200, limited=True))]))
        self.assertLessEqual(len(raw), 65536)

    def test_native_title_truncation_marker_fits_inside_output_cap(self):
        prefix = "駅" * 512
        proc = child(replies(dict(PAGE, title=prefix + "…", limited=["title"])))
        with patch.object(worker, "Popen", return_value=proc):
            status, raw = self.run_worker()
        self.assertEqual(status, 0)
        data = json.loads(raw)["results"][0]["data"]
        self.assertEqual(data["title"], prefix[:511] + "…")
        self.assertIs(data["limited"], True)
        for title, limited in ((prefix + "…", []), (prefix + "X", ["title"]), (prefix + "X…", ["title"])):
            proc = child(replies(dict(PAGE, title=title, limited=limited)))
            with patch.object(worker, "Popen", return_value=proc):
                self.assertEqual(self.run_worker(), FAILED)

    def test_discovery_errors_and_bad_replies_do_not_publish_or_retry(self):
        for wire in (replies(name="dashdom_navigate"), b"not JSON\n", b"x" * 1048577,
                     replies().replace(b'"id":1', b'"id":true', 1)):
            proc = child(wire)
            with patch.object(worker, "Popen", return_value=proc):
                self.assertEqual(self.run_worker(), FAILED)
            self.assertNotIn("tools/call", [row["method"] for row in proc.frames])
        for proc in [child(replies(error=True)), child(replies(), status=7),
                     *(child(replies(dict(PAGE, **change))) for change in
                       (dict(status=403), dict(status=True), dict(limited=False),
                        dict(text="x" * 4001), dict(title="x" * 513)))]:
            with patch.object(worker, "Popen", return_value=proc) as launch:
                self.assertEqual(self.run_worker(), FAILED)
            launch.assert_called_once()
            self.assertEqual([row["method"] for row in proc.frames].count("tools/call"), 1)

    def test_deadline_includes_discovery_and_suppresses_late_read(self):
        proc = child(replies())
        now = 0
        original = proc.stdin.write

        def delayed(raw):
            nonlocal now
            if json.loads(raw)["method"] == "tools/list":
                now = 15
            return original(raw)

        proc.stdin.write = delayed
        with patch.object(worker, "Popen", return_value=proc), patch.object(worker, "monotonic", lambda: now):
            self.assertEqual(self.run_worker(), FAILED)
        self.assertEqual([entry["method"] for entry in proc.frames],
                         ["initialize", "notifications/initialized", "tools/list"])

    def test_real_stalled_child_is_killed_and_reaped(self):
        children = []

        def launch(_, **kwargs):
            process = subprocess.Popen([sys.executable, "-I", "-B", "-c",
                                        "import time; time.sleep(30)"], **kwargs)
            children.append(process)
            return process

        with patch.object(worker, "Popen", side_effect=launch):
            try:
                self.assertEqual(self.run_worker(line(dict(self.claim, timeout_ms=1000))), FAILED)
                self.assertEqual(len(children), 1)
                self.assertIsNotNone(children[0].returncode)
                self.assertNotEqual(children[0].returncode, 0)
                self.assertTrue(children[0].stdin.closed and children[0].stdout.closed)
            finally:
                for process in children:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=5)

    def test_unconfirmed_cleanup_has_no_reply(self):
        proc = child(replies())
        proc.wait.side_effect = subprocess.TimeoutExpired("private", 1)
        proc.kill.side_effect = None
        with patch.object(worker, "Popen", return_value=proc):
            self.assertEqual(self.run_worker(), (2, b""))
        proc.kill.assert_called_once()

    def test_native_reader_discovery_without_dispatch(self):
        if NATIVE is None:
            self.skipTest("Pass --dashdom for native MCP discovery")
        check = worker._check_reader
        seen = []

        def stop_at_discovery(info, catalog, fields):
            check(info, catalog, fields)
            seen.append(info["serverInfo"]["name"])
            raise RuntimeError("End fixture before any tools/call")

        # This allowed origin is only a startup setting. There is no read URL.
        with patch.object(worker, "_check_reader", stop_at_discovery), self.assertRaises(ValueError):
            worker._read(NATIVE, "https://example.org", "", monotonic() + 15)
        self.assertEqual(seen, ["dashdom-reader"])

    def test_native_reader_denies_reserved_origin_offline(self):
        if NATIVE is None:
            self.skipTest("Pass --dashdom for the native policy check")
        self.host["resources"] = {"guide": "https://reader.invalid/start"}
        self.config.write_bytes(line(self.host))
        self.args[-1] = str(NATIVE)
        self.claim["binding"] = worker.binding(**self.host)
        with patch.object(worker, "Popen", wraps=subprocess.Popen) as launch:
            self.assertEqual(self.run_worker(), FAILED)
        launch.assert_called_once()
        run = subprocess.run([sys.executable, "-I", "-B", worker.__file__, *self.args],
                             input=line(self.claim), capture_output=True, timeout=15)
        self.assertEqual((run.returncode, run.stdout), FAILED)
        self.assertEqual(run.stderr, b"")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    options, extra = parser.parse_known_args()
    NATIVE = options.dashdom.resolve(strict=True) if options.dashdom else None
    unittest.main(argv=[sys.argv[0], *extra])
