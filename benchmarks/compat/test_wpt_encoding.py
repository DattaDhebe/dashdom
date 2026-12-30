"""Check the local Encoding adapter without downloads or real browsers."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wpt_encoding as wpt


class Encoding(unittest.TestCase):
    def test_reject_unverified_file_before_launch(self):
        with TemporaryDirectory() as folder, patch.object(wpt, "engines") as launch:
            inputs = Path(folder)
            files = {f"{i}.js": (hashlib.sha256(b"test()").hexdigest(), [str(i)]) for i in range(3)}
            for name in files:
                (inputs / name).write_bytes(b"test()")
            with patch.object(wpt, "FILES", files):
                self.assertEqual(len(wpt.load(inputs)), 3)
                (inputs / "2.js").write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    wpt.run(SimpleNamespace(data=inputs))
                launch.assert_not_called()

    def test_partial_or_reordered_output_never_passes(self):
        names = ["a", "b"]
        a, b = ["a", "pass"], ["b", "pass"]
        for rows in ([a], [a, a], [b, a], [a, b, b], [a, ["b", "unknown"]]):
            self.assertNotIn("pass", wpt.outcomes([json.dumps(rows)], names))
        for texts in ([], ["invalid"], ["[]", "[]"]):
            self.assertNotIn("pass", wpt.outcomes(texts, names))
        rows = [a, ["b", "exception"]]
        self.assertEqual(wpt.outcomes([json.dumps(rows)], names), ["pass", "exception"])

    def test_control_and_request_count(self):
        server = SimpleNamespace(server_port=1, count_lock=Lock(), requests=0)
        for control, requests, expected in (([], 1, "pass"), (["x"], 1, "already_present"),
                                            ([], 2, "request_count")):
            def read(url, task):
                server.requests += requests
                return ['[["a","pass"]]'] if task["javascript"] else control

            agent = SimpleNamespace(read=read)
            self.assertEqual(wpt.attempt(server, agent, ["a"], {"id": "check"}, b""), [expected])

    def test_recorded_window_results(self):
        path = Path(__file__).resolve().parents[2] / "docs/results/web-api/wpt-encoding.json"
        report = json.loads(path.read_bytes())
        self.assertEqual(report["revision"], wpt.REVISION)
        self.assertEqual(report["realm"], "window")
        self.assertEqual(report["public_corpus_credit"], 0)
        self.assertEqual(report["sha256"], {name: spec[0] for name, spec in wpt.FILES.items()})
        self.assertEqual([(r["id"], r["name"]) for r in report["cases"]],
                         [(f"{key}#{i}", name) for key, (_, names) in wpt.FILES.items()
                          for i, name in enumerate(names, 1)])
        self.assertEqual(report["summary"], wpt.summarize(report["cases"], report["versions"]))
        self.assertEqual(report["summary"]["verified_by_all_four"], 17)


if __name__ == "__main__":
    unittest.main()
