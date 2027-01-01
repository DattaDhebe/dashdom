"""Offline driver checks using local synthetic checkpoint and process records."""

import contextlib
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_seven_day
import week_status as monitor


class DriverChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "week-process.json"
        self.args = monitor.options(["--process", str(self.path), "--sha256", "a" * 64,
                                     "--version", "1.9.0", "--max-rss-mib", "512"])
        self.data = dict(test_seven_day.synthetic(), system="Windows")
        self.metadata = dict(Pid=123, Started="2025-12-31T23:59:59.1234567Z",
                             Checkpoint=str(self.args.checkpoint), Binary="must not be opened",
                             Harness="a" * 40)
        self.path.write_text(json.dumps(self.metadata), encoding="utf-8-sig")
        self.created = monitor.creation(self.metadata["Started"])
        self.now = datetime(2026, 1, 1, 0, 10, tzinfo=timezone.utc)

    def test_live_exited_missing_and_reuse_at_native_precision(self):
        for created, alive, expected in [(self.created, True, "live"), (self.created, False, "exited"),
                                         (None, False, "missing"), (self.created - 1, True, "pid_reused")]:
            with (self.subTest(expected=expected), patch.object(sys, "platform", "win32"),
                  patch.object(monitor, "windows_process", return_value=(created, alive, 700000)) as query):
                self.assertEqual(monitor.inspect_driver(self.args, self.data, self.now), (expected, None))
                query.assert_called_once_with(123)

    def test_reboot_hint_never_overrides_observed_process(self):
        for created, expected, warning in [(None, "missing", "reboot_or_clock_change"),
                                            (self.created + 1, "pid_reused", "reboot_or_clock_change"),
                                            (self.created, "live", None)]:
            with (self.subTest(expected=expected), patch.object(sys, "platform", "win32"),
                  patch.object(monitor, "windows_process", return_value=(created, True, 3000))):
                self.assertEqual(monitor.inspect_driver(self.args, self.data, self.now), (expected, warning))

    def test_driver_telemetry_cannot_change_verdict_or_write_files(self):
        for state in ("running", "failed", "interrupted", "passed"):
            with self.subTest(state=state), patch.object(sys, "platform", "win32"):
                data = dict(self.data, status=state)
                self.args.checkpoint.write_bytes(json.dumps(data).encode())
                expected = monitor.week.check(data, self.args)
                saved = {file: file.read_bytes() for file in self.path.parent.iterdir()}
                with patch.object(monitor, "windows_process", side_effect=PermissionError("private")):
                    result = monitor.inspect(self.args)
                self.assertEqual(result.pop("driver"), "unverifiable")
                self.assertIsNone(result.pop("boot_warning"))
                self.assertTrue(monitor.week.utc(result.pop("observed_utc")))
                self.assertEqual(result, expected)
                self.assertIs(result["accepted"], state == "passed")
                self.assertEqual(saved, {file: file.read_bytes() for file in self.path.parent.iterdir()})

    def test_live_driver_cannot_turn_partial_counters_into_a_pass(self):
        data = dict(self.data, status="running", phase="completed_round", rounds_passed=389,
                    samples_passed=38900, checkpoint_utc="2026-01-01T06:28:07+00:00")
        data.pop("clean_exit")
        self.args.checkpoint.write_bytes(json.dumps(data).encode())
        with (patch.object(sys, "platform", "win32"),
              patch.object(monitor, "windows_process", return_value=(self.created, True, 700000))):
            result = monitor.inspect(self.args)
        self.assertEqual(result["driver"], "live")
        self.assertEqual(result["status"], "running_or_stopped")
        self.assertEqual(result["rounds_passed"], 389)
        self.assertIsNone(result["clean_exit"])
        self.assertFalse(result["accepted"])

    def test_missing_or_malformed_sidecar_never_redirects_to_another_checkpoint(self):
        self.args.checkpoint.write_bytes(json.dumps(dict(self.data, status="running")).encode())
        self.path.unlink()
        bad = [dict(self.metadata, **change) for change in
               ({"Pid": True}, {"Pid": -1}, {"Started": "2025-12-31T23:59:59.123456Z"},
                {"Started": "2025-12-25T23:59:59.1234567Z"}, {"Checkpoint": "//remote/share/doc"})]
        for blob in (None, b'{"Pid":123,"Pid":456}', b'x' * (monitor.week.MAX_BYTES + 1),
                     *(json.dumps(row).encode() for row in bad)):
            if blob is not None:
                self.path.write_bytes(blob)
            with (patch.object(sys, "platform", "win32"),
                  patch.object(monitor, "windows_process") as query):
                result = monitor.inspect(self.args)
                self.assertEqual(result["driver"], "unverifiable")
                self.assertEqual(result["status"], "running_or_stopped")
                self.assertFalse(result["accepted"])
                query.assert_not_called()

    def test_off_host_or_wrong_identity_cannot_prove_liveness(self):
        self.args.checkpoint.write_bytes(json.dumps(self.data).encode())
        with patch.object(sys, "platform", "linux"), patch.object(monitor, "windows_process") as query:
            self.assertEqual(monitor.inspect(self.args)["driver"], "unverifiable")
            self.args.sha256 = "b" * 64
            with self.assertRaises(ValueError):
                monitor.inspect(self.args)
            query.assert_not_called()

    def test_cli_rejects_network_and_non_sidecar_names(self):
        for path in ("week.json", "-process.json", "//host/share/week-process.json",
                     r"\\host\share\week-process.json"):
            with self.subTest(path=path), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                monitor.options(["--process", path, "--sha256", "a" * 64, "--version", "1.9.0",
                                 "--max-rss-mib", "512"])

    @unittest.skipUnless(sys.platform == "win32", "Windows process identity")
    def test_windows_current_process(self):
        created, alive, uptime = monitor.windows_process(os.getpid())
        self.assertTrue(alive)
        self.assertGreater(created, 0)
        self.assertGreater(uptime, 0)
        self.assertEqual(monitor.windows_process(os.getpid())[0], created)


if __name__ == "__main__":
    unittest.main()
