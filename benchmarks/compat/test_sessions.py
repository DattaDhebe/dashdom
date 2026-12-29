"""Offline checks for the ten-session verification driver."""

import json
from pathlib import Path
from queue import Queue
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions


class FakeWorker:
    def __init__(self):
        self.serial = 2
        self.sent = []
        self.replies = Queue()

    def send(self, method, params, id):
        self.sent.append(params["arguments"]["session_id"])


class SessionTests(unittest.TestCase):
    def test_out_of_order_replies_follow_their_request_id(self):
        worker = FakeWorker()
        worker.replies.put(json.dumps({"jsonrpc": "2.0", "method": "notifications/progress"}))
        for key in range(12, 2, -1):
            worker.replies.put(json.dumps({"jsonrpc": "2.0", "id": key,
                                          "result": {"structuredContent": key}}))
        pending = sessions.batch(worker, "dashdom_snapshot", lambda _: {})
        self.assertEqual(next(pending), (sessions.SESSIONS[-1], 12))
        self.assertEqual(worker.sent, list(sessions.SESSIONS))
        self.assertEqual(list(pending), list(zip(reversed(sessions.SESSIONS[:-1]), range(11, 2, -1))))

    def test_duplicate_reply_cannot_count_as_another_session(self):
        worker = FakeWorker()
        reply = json.dumps({"jsonrpc": "2.0", "id": 3, "result": {"structuredContent": {}}})
        worker.replies.put(reply)
        worker.replies.put(reply)
        with self.assertRaises(ValueError):
            list(sessions.batch(worker, "dashdom_snapshot", lambda _: {}))

    def test_one_incorrect_value_fails_the_batch(self):
        class Site:
            origin = "http://127.0.0.1"

        def replies(worker, tool, arguments):
            for session in sessions.SESSIONS:
                text = ""
                if tool == "dashdom_click":
                    text = f"owner={session}|{session}|{session}|{session}|{session}"
                    if session == "tab-03":
                        text = text.replace("|tab-03", "|tab-04", 1)
                yield session, {"url": f"{Site.origin}/open/{session}", "status": 200, "text": text}

        report = {"checks": dict.fromkeys(sessions.PHASES, 0)}
        with patch.object(sessions, "batch", replies), self.assertRaises(ValueError):
            sessions.verify(None, Site(), report)
        self.assertEqual(report["failed_session"], "tab-03")
        self.assertEqual(report["checks"]["open"], 10)
        self.assertEqual(report["checks"]["interact"], 3)


if __name__ == "__main__":
    unittest.main()
