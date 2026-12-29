"""Portable macOS launcher checks, with live worker checks on Apple hosts only."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_worker
import macos_limits as mac
import report
from worker_budget import Budget, resolve_budget


BINARY = None
EXPECTED = dict(cpu_seconds=30, open_files=256, file_size_bytes=0, core_bytes=0)


def fake_resource():
    infinity = 2**63 - 1
    state = {"cpu": (infinity, infinity), "files": (1024, infinity),
             "size": (infinity, infinity), "core": (0, infinity)}
    return SimpleNamespace(RLIMIT_CPU="cpu", RLIMIT_NOFILE="files", RLIMIT_FSIZE="size",
                           RLIMIT_CORE="core", RLIM_INFINITY=infinity,
                           getrlimit=state.__getitem__, setrlimit=state.__setitem__, state=state)


class MacOSLimitsTests(unittest.TestCase):
    def test_no_memory_ceiling_or_ambiguous_policy(self):
        self.assertEqual(resolve_budget(macos_limits=True), Budget(120, None))
        self.assertEqual(resolve_budget(macos_limits=True, cpu_seconds=1), Budget(1, None))
        cases = [dict(memory_mib=256), dict(cpu_seconds=121), dict(cpu_seconds=False),
                 dict(linux_sandbox=True), dict(windows_job=True), dict(isolated_reads=True)]
        with patch.object(isolated_worker.subprocess, "Popen") as start:
            for args in cases:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    resolve_budget(macos_limits=True, **args)
            with patch.object(sys, "platform", "darwin"):
                for args in [*cases, dict(image="trusted:local")]:
                    with self.subTest(args=args), self.assertRaises(ValueError):
                        isolated_worker.Worker("unused", macos_limits=True, **args)
            for platform in ("linux", "win32"):
                with patch.object(sys, "platform", platform), self.assertRaises(ValueError):
                    isolated_worker.Worker("unused", macos_limits=True)
            start.assert_not_called()

    def test_lower_inherited_limits_and_effective_readback(self):
        api = fake_resource()
        api.state.update(cpu=(35, 60), files=(128, 192))
        self.assertEqual(mac._limits(api, 90, apply=True), dict(EXPECTED, cpu_seconds=35, open_files=128))
        self.assertEqual(api.state, dict(cpu=(35, 35), files=(128, 128), size=(0, 0), core=(0, 0)))
        api.setrlimit = Mock()
        with self.assertRaisesRegex(RuntimeError, "verify"):
            mac._limits(api, 15, apply=True)

    def test_confirmation_is_sent_only_after_verification_and_closed_before_exec(self):
        api = fake_resource()
        events = Mock()
        events.write.return_value = mac.RECORD.size
        command = ["/worker", "--allow-origin=https://example.org", "mcp"]
        with (patch.object(sys, "platform", "darwin"), patch.dict(sys.modules, resource=api),
              patch.object(mac.os, "write", events.write), patch.object(mac.os, "close", events.close),
              patch.object(mac.os, "execv", events.execv)):
            mac.launch(8, 30, command)
            self.assertEqual(events.mock_calls, [call.write(8, mac.RECORD.pack(30, 256, 0, 0)),
                                                 call.close(8), call.execv("/worker", command)])
            events.reset_mock()
            api.setrlimit = Mock(side_effect=OSError("Unavailable"))
            with self.assertRaises(OSError):
                mac.launch(8, 20, command)
            self.assertEqual(events.mock_calls, [call.close(8)])

    def test_corrupt_partial_and_missing_readback_are_rejected(self):
        selector = MagicMock()
        with (patch.object(mac.selectors, "DefaultSelector", return_value=selector),
              patch.object(mac.os, "read") as read):
            selector.__enter__.return_value.select.return_value = [True]
            good = mac.RECORD.pack(30, 256, 0, 0)
            for record in (b"", good[:-1], good + b"x", mac.RECORD.pack(40, 256, 0, 0)):
                with self.subTest(record=record), self.assertRaises(RuntimeError):
                    read.return_value = record
                    mac._confirm(7, EXPECTED)
            read.return_value = good
            self.assertEqual(mac._confirm(7, EXPECTED), EXPECTED)
            selector.__enter__.return_value.select.return_value = []
            with self.assertRaises(TimeoutError):
                mac._confirm(7, EXPECTED)

    def test_failed_confirmation_closes_pipes_and_reaps_child(self):
        with (patch.object(sys, "platform", "darwin"), patch.dict(sys.modules, resource=fake_resource()),
              patch.object(mac.os, "pipe", return_value=(7, 8)), patch.object(mac.os, "close") as close,
              patch.object(mac.subprocess, "Popen") as start, patch.object(mac, "_confirm", side_effect=TimeoutError)):
            with self.assertRaises(TimeoutError):
                mac.start(["/worker", "mcp"], 30)
            self.assertEqual(start.call_args.kwargs["pass_fds"], (8,))
            self.assertEqual(close.call_args_list, [call(8), call(7)])
            start.return_value.kill.assert_called_once_with()
            start.return_value.__exit__.assert_called_once()

    def test_no_handshake_or_native_fallback_on_launch_failure(self):
        binary = str(Path(__file__).resolve())
        with (patch.object(sys, "platform", "darwin"),
              patch.object(isolated_worker.shutil, "which", return_value=binary),
              patch.object(mac, "start", side_effect=RuntimeError("Unavailable")) as launch,
              patch.object(isolated_worker.subprocess, "Popen") as plain,
              patch.object(isolated_worker.DashDOM, "__init__") as handshake):
            with self.assertRaisesRegex(RuntimeError, "Unavailable"):
                isolated_worker.Worker(binary, macos_limits=True, cpu_seconds=24,
                                       allowed_origins=["https://example.org"])
            self.assertEqual(launch.call_args.args, ([binary, "--allow-origin=https://example.org", "mcp"], 24))
            plain.assert_not_called()
            handshake.assert_not_called()

    def test_report_rejects_missing_or_wider_limits(self):
        worker = Mock()
        worker._proc.args = ["python", "-I", "-B", "-S", "macos_limits.py"]
        budget = resolve_budget(macos_limits=True, cpu_seconds=30)
        for values in (None, {}, dict(EXPECTED, cpu_seconds=40), dict(EXPECTED, open_files=512),
                       dict(EXPECTED, file_size_bytes=1), dict(EXPECTED, core_bytes=1)):
            worker._macos_limits = values
            with self.assertRaises(ValueError):
                report.macos_policy(worker, budget)
        worker._macos_limits = EXPECTED
        self.assertEqual(report.macos_policy(worker, budget), dict(EXPECTED, source="launcher-before-exec"))


@unittest.skipUnless(sys.platform == "darwin", "Requires a native macOS host")
class MacOSLiveWorkers(unittest.TestCase):
    def test_limits_survive_exec_in_a_disposable_child(self):
        # A new Python interpreter reads only its own process limits.
        code = """import json, resource as r
print(json.dumps([r.getrlimit(key) for key in (r.RLIMIT_CPU, r.RLIMIT_NOFILE, r.RLIMIT_FSIZE, r.RLIMIT_CORE)]))
"""
        child, confirmed = mac.start([sys.executable, "-I", "-B", "-S", "-c", code], 30,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        with child:
            try:
                data, _ = child.communicate(timeout=15)
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertEqual(child.returncode, 0)
        self.assertEqual(json.loads(data), [[confirmed[name]] * 2 for name in mac.FIELDS])
        self.assertIn(confirmed["open_files"], range(1, 257))
        self.assertIn(confirmed["cpu_seconds"], range(1, 31))
        self.assertEqual((confirmed["file_size_bytes"], confirmed["core_bytes"]), (0, 0))

    def test_real_worker_discovery_and_cleanup(self):
        if not BINARY:
            self.skipTest("Supply --dashdom to check a real native worker")
        with isolated_worker.Worker(BINARY, macos_limits=True, cpu_seconds=30) as worker:
            self.assertIn("dashdom_navigate", {item["name"] for item in worker.tools})
            self.assertIn(worker._macos_limits["cpu_seconds"], range(1, 31))
            self.assertIsNone(worker._proc.poll())
        self.assertEqual(worker._proc.returncode, 0)
        self.assertFalse(Path(worker.folder.name).exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    args, rest = parser.parse_known_args()
    if args.dashdom and sys.platform != "darwin":
        parser.error("Run with --dashdom on a macOS host")
    BINARY = args.dashdom
    unittest.main(argv=[sys.argv[0], *rest])
