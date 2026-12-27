"""Offline checks for the paired reply-byte comparison."""

from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure_replies as replies
from workload import case


def line(**message):
    return json.dumps(dict(jsonrpc="2.0", **message), ensure_ascii=False).encode() + b"\n"


def response(index, value, text=None):
    content = [{"type": "text", "text": json.dumps(value) if text is None else text}]
    return line(id=index, result={"structuredContent": value, "content": content})


def reader(wire):
    with patch.object(replies.gzip, "open", return_value=BytesIO(wire)):
        return replies.Playback("in-memory")


class ReplyTests(unittest.TestCase):
    def test_form_counts_all_frames_and_uses_live_refs(self):
        task = case("combined", 39278)
        url = "http://127.0.0.1:12345" + task.prefix
        page = dict(url=url, revision=1)
        controls = [dict(tag=tag, reference=ref, text="") for tag, ref in
                    [("button", "submit"), ("input", "code"), ("select", "os")]]
        wire = (response(1, dict(page, elements=controls))
                + response(2, page) + response(3, page) + response(4, page)
                + line(method="notifications/message", params={"data": "東京"})
                + response(5, dict(page, title="", text=task.answer)))
        row = replies.observe(reader(wire), "candidate", task, url)
        self.assertIsNone(row["error"])
        self.assertEqual(row["answer"], task.answer)
        self.assertEqual(row["response_bytes"], len(wire))
        self.assertEqual(sum(c["bytes"] for c in row["calls"]), len(wire))
        self.assertEqual([c["name"] for c in row["calls"]],
                         ["dashdom_navigate", "dashdom_fill", "dashdom_fill", "dashdom_click", "dashdom_wait"])
        self.assertEqual([c["arguments"]["element_ref"] for c in row["calls"][1:4]], ["os", "code", "submit"])
        self.assertEqual(row["calls"][-1]["arguments"]["selector"], "#ready")

    def test_missing_or_inconsistent_data_fails(self):
        task = case("japanese", 45)
        url = "http://127.0.0.1:12345" + task.prefix
        page = dict(url=url, title=task.answer[0], text=task.answer[1])
        for wire in (b"", response(1, page, "{}"), response(1, dict(page, url="unrelated"))):
            with self.subTest(wire=wire):
                result = replies.observe(reader(wire), "candidate", task, url)
                self.assertIsNotNone(result["error"])
                self.assertEqual(len(result["calls"]), 1)

    def test_threshold_is_inclusive_and_applies_per_trial(self):
        for size, passed in [(49, True), (50, True), (51, False)]:
            totals = dict(baseline=dict(response_bytes=100), candidate=dict(response_bytes=size))
            self.assertEqual(replies.compare(totals)["passed"], passed)

    def test_replay_recomputes_bytes_and_rejects_missing_events(self):
        # A small trace through the real JSON-RPC decoder. The two sides are
        # deliberately equal in size, so the byte gate must remain closed.
        task = case("japanese", 9432)
        base = "http://127.0.0.1:12345"
        url = base + task.prefix
        hello = dict(protocolVersion=replies.PROTOCOL, serverInfo={"name": "dashdom"})
        start = line(id=1, result=hello) + line(id=2, result={"tools": []})
        frame = response(3, dict(url=url, revision=1, title=task.answer[0], text=task.answer[1]))
        events = [dict(kind="meta", format=1, workload=replies.FROZEN_SHA256, seeds=[1], blocks=1,
                       timeout_ms=replies.TIMEOUT_MS, retries=0, protocol=replies.PROTOCOL,
                       cache="no-store", harness={}, baseline="fixture", baseline_sha256="a",
                       binaries={"baseline": {"sha256": "a"}, "candidate": {"sha256": "b"}}),
                  dict(kind="trial", trial=1, base=base)]
        for side in replies.SIDES:
            events.append(dict(kind="start", trial=1, side=side, response_bytes=len(start), cold_ns=1,
                               protocol=replies.PROTOCOL, tools=[], server=hello["serverInfo"]))
        for side in replies.SIDES:
            args = {"url": url} if side == "baseline" else {"url": url, "view": "text"}
            calls = [dict(name="dashdom_navigate", arguments=args, bytes=len(frame))]
            events.append(dict(kind="sample", trial=1, block=1, side=side, name=task.name, seed=task.seed,
                               calls=calls, answer=task.answer, error=None, response_bytes=len(frame),
                               requests=[task.prefix], timeout=False, correct=True))
        for side in reversed(replies.SIDES):
            events.append(dict(kind="stop", trial=1, side=side, clean=True))
        events.extend([dict(kind="end", trial=1, requests=2), dict(kind="complete")])
        cases = [(1, side, task) for side in replies.SIDES]
        with (patch.multiple(replies, SEEDS=(1,), BLOCKS=1, harness=lambda: {}, cases=lambda _: cases),
              patch.object(replies.gzip, "open", side_effect=lambda *_: BytesIO(start + frame)),
              patch.object(Path, "read_bytes", side_effect=lambda: b"\n".join(json.dumps(e).encode() for e in events))):
            self.assertFalse(replies.analyze(Path("."))["accepted"])
            events[5]["response_bytes"] -= 1
            with self.assertRaisesRegex(ValueError, "response_bytes"):
                replies.analyze(Path("."))
            events.pop(5)
            with self.assertRaisesRegex(ValueError, "sample"):
                replies.analyze(Path("."))

    def test_schedule_pairs_all_twenty_tasks_and_balances_order(self):
        for seed in replies.SEEDS:
            rows = list(replies.cases(seed))
            self.assertEqual(len(rows), 41 * 40)
            self.assertEqual(sum(rows[i][1] == "baseline" for i in range(40, len(rows), 40)), 20)
            for start in range(0, len(rows), 40):
                pairs = rows[start:start+40]
                self.assertEqual({(b, t.name, t.seed) for b, _, t in pairs[:20]},
                                 {(b, t.name, t.seed) for b, _, t in pairs[20:]})
                self.assertEqual({s for _, s, _ in pairs[:20]}, set(replies.SIDES) - {pairs[-1][1]})


if __name__ == "__main__":
    unittest.main()
