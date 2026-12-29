"""Offline checks for the module comparison. No browsers, sockets or subprocesses."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import import_meta as m

ORIGIN = "http://127.0.0.1:5123"
TRACE = [m.PAGE, m.ENTRY, m.FINAL]
ANSWERS = [ORIGIN + value if value.startswith("/") else value for value in m.EXPECTED.values()]


class Resolution(unittest.TestCase):
    def test_exact_traffic_and_static_control(self):
        self.assertFalse(m.compare(ORIGIN, False, ["pending"], [m.PAGE]))
        self.assertTrue(m.compare(ORIGIN, False, [], [m.PAGE]))
        self.assertTrue(m.compare(ORIGIN, False, ["pending"], TRACE))
        texts = [json.dumps(ANSWERS)]
        self.assertFalse(m.compare(ORIGIN, True, texts, TRACE))
        for trace in [TRACE[:-1], TRACE + ["/nested.js"], TRACE + [m.ENTRY], TRACE[::-1]]:
            self.assertEqual(m.compare(ORIGIN, True, texts, trace), ["requests"])
        for bad in [[], texts * 2, ["pending"], ["[]"]]:
            self.assertEqual(m.compare(ORIGIN, True, bad, TRACE), ["output"])

    def test_each_answer_is_checked_including_origin_and_fragment(self):
        for index, key in enumerate(m.EXPECTED):
            answers = ANSWERS.copy()
            answers[index] = answers[index][:-1]
            self.assertEqual(m.compare(ORIGIN, True, [json.dumps(answers)], TRACE), [key])
        self.assertTrue(m.compare(ORIGIN + "0", True, [json.dumps(ANSWERS)], TRACE))

    def test_only_expected_loopback_gets(self):
        def allowed(path, kind="script", method="GET", enabled=True):
            req = SimpleNamespace(method=method, resource_type=kind, url=ORIGIN + path)
            return m.permitted(ORIGIN, enabled, req)

        self.assertTrue(allowed(m.PAGE, "document", enabled=False))
        self.assertTrue(allowed(m.ENTRY))
        self.assertTrue(allowed(m.FINAL))
        self.assertFalse(allowed(m.ENTRY, enabled=False))
        self.assertFalse(allowed(m.ENTRY, method="POST"))
        self.assertFalse(allowed(m.FINAL, "fetch"))
        self.assertFalse(allowed("/nested.js"))
        self.assertFalse(allowed("0" + m.ENTRY))

    @patch.object(m.subprocess, "check_output")
    def test_native_command_is_pinned_to_one_origin(self, command):
        command.return_value = json.dumps({"url": ORIGIN + m.PAGE, "elements": [{"text": "pending"}]})
        for enabled in (False, True):
            self.assertEqual(m.native("local", ORIGIN, enabled), ["pending"])
            args = command.call_args.args[0]
            self.assertEqual(args[1:4], ["--allow-private-network", "--allow-origin", ORIGIN])
            self.assertEqual("--no-js" in args, not enabled)
            self.assertEqual("--wait-for" in args, enabled)


if __name__ == "__main__":
    unittest.main()
