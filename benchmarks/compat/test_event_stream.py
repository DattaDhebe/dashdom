"""Check saved stream observations and the scoring rules without starting browsers."""
import hashlib
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import event_stream as stream


class StreamStudy(unittest.TestCase):
    def test_response_must_be_open_with_exactly_one_subscription(self):
        origin = "http://127.0.0.1:80"
        values = [origin if x == "<origin>" else x for x in stream.EXPECTED.values()]
        paths = [stream.PAGE, stream.STREAM]
        texts = [json.dumps(values)]
        self.assertEqual(stream.compare(origin, True, texts, paths, True), [])
        self.assertEqual(stream.compare(origin, True, texts, paths, False), ["eof"])
        self.assertEqual(stream.compare(origin, True, texts, paths * 2, True), ["requests"])
        self.assertEqual(stream.compare(origin, False, texts, paths[:1], False), ["control"])
        self.assertEqual(stream.compare(origin, True, texts * 2, paths, True), ["output"])
        values[1] = False  # Must not match integer 0.
        self.assertEqual(stream.compare(origin, True, [json.dumps(values)], paths, True),
                         ["connecting"])

    def test_saved_comparison(self):
        directory = Path(__file__).resolve().parents[2] / "docs/results/web-api"
        digest = hashlib.sha256(b"\0".join((stream.HTML, *stream.CHUNKS))).hexdigest()
        versions, binaries = {}, set()
        for phase in ("before", "after"):
            report = json.loads((directory / f"sse-{phase}.json").read_bytes())
            self.assertEqual(report["format"], "dashdom-local-event-stream-v1")
            self.assertEqual(report["fixture_sha256"], digest)
            self.assertEqual(report["public_corpus_credit"], 0)
            self.assertEqual(report["expected"], stream.EXPECTED)
            self.assertIs(report["verified_by_all"], phase == "after")
            self.assertTrue(re.fullmatch("[0-9a-f]{64}", report["dashdom_sha256"]))
            binaries.add(report["dashdom_sha256"])
            self.assertEqual(set(report["engines"]), {"dashdom", "chrome", "edge", "firefox"})
            for engine, row in report["engines"].items():
                self.assertTrue(row["version"])
                if engine != "dashdom":
                    self.assertEqual(versions.setdefault(engine, row["version"]), row["version"])
                self.assertEqual(row["control"], dict(requests=[stream.PAGE], failed=[]))
                expected = engine != "dashdom" or phase == "after"
                self.assertIs(row["passed"], expected)
                self.assertEqual(row["scripted"], dict(
                    failed=[] if expected else ["requests"],
                    requests=[stream.PAGE, stream.STREAM] if expected else [stream.PAGE],
                    delivered_before_eof=expected, hold_expired=False))
        self.assertEqual(len(binaries), 2)


if __name__ == "__main__":
    unittest.main()
