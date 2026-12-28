"""Offline preflight and launch tests. Never start a worker or a hardware job."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dedicated_linux as bench


class PreflightTests(unittest.TestCase):
    def test_requires_unified_finite_current_group(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cgroup.controllers").touch()
            group = root / "user.slice" / "bench.scope"
            group.mkdir(parents=True)
            membership = "0::/user.slice/bench.scope\n"
            limits = {"cpu.max": "200000 100000", "memory.max": "2147483648"}
            for name, content in limits.items():
                (group / name).write_text(content + "\n")
            self.assertEqual(bench.read_limits(membership, root), limits)
            for bad in ("1:cpu:/", "0::/../outside", "0::/\n0::/user.slice/bench.scope"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    bench.read_limits(bad, root)
            for name, bad in (("cpu.max", "max 100000"), ("cpu.max", "200000 0"),
                              ("cpu.max", "1"), ("memory.max", "max"), ("memory.max", "0")):
                (group / name).write_text(bad)
                with self.subTest(limit=bad), self.assertRaises(ValueError):
                    bench.read_limits(membership, root)
                (group / name).write_text(limits[name])

    @patch.object(bench.platform, "system", return_value="Linux")
    @patch.object(bench.platform, "machine", return_value="x86_64")
    @patch.object(bench.os, "geteuid", return_value=1000, create=True)
    @patch.object(bench.subprocess, "run")
    def test_host_checks_fail_closed(self, run, uid, machine, system):
        for platform_name, arch, user in (
                ("Windows", "x86_64", 1000), ("Linux", "aarch64", 1000), ("Linux", "x86_64", 0)):
            system.return_value, machine.return_value, uid.return_value = platform_name, arch, user
            with self.subTest(platform=platform_name, arch=arch, uid=user), self.assertRaises(ValueError):
                bench.check_host()
        run.assert_not_called()
        uid.return_value = 1000
        for code, result in ((0, "kvm"), (0, "docker"), (127, ""), (1, "")):
            run.return_value = CompletedProcess([], code, result, "")
            with self.subTest(result=result), self.assertRaises(ValueError):
                bench.check_host()
        run.return_value = CompletedProcess([], 1, "none\n", "")
        with patch.object(Path, "read_text", return_value="flags : hypervisor"):
            with self.assertRaisesRegex(ValueError, "hypervisor"):
                bench.check_host()
        with patch.object(Path, "read_text", side_effect=["flags : sse", "0::/scope"]), \
                patch.object(bench, "read_limits", return_value={}) as limits, \
                patch.object(bench.os, "sched_getaffinity", return_value={1, 0}, create=True), \
                patch.object(bench.platform, "release", return_value="test"):
            self.assertEqual(bench.check_host()["affinity"], [0, 1])
            limits.assert_called_once_with("0::/scope", Path("/sys/fs/cgroup"))

    def test_rejects_unverified_binary(self):
        with TemporaryDirectory() as tmp:
            exe = Path(tmp) / "lightpanda"
            exe.write_bytes(b"wrong digest")
            with patch.object(bench.os, "access", return_value=True), self.assertRaisesRegex(
                    ValueError, "Lightpanda"):
                bench.check_binaries({"lightpanda": exe})


class LauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Temporary paths can use 8.3 names on Windows or symlinks on
        # macOS. The launcher writes canonical paths into its plan.
        requested = Path(tmp.name) / "results"
        self.out = requested.resolve()
        self.options = ["--out", str(requested)]
        self.launch = ["run", "--exclusive-host", *self.options]
        self.stdout = StringIO()
        self.enterContext(redirect_stdout(self.stdout))
        self.enterContext(redirect_stderr(StringIO()))
        self.run = self.enterContext(patch.object(bench.subprocess, "run"))
        self.host = self.enterContext(patch.object(bench, "check_host", return_value={}))
        self.binaries = self.enterContext(patch.object(bench, "check_binaries", return_value={}))

    def test_plan_is_offline_and_check_only_reads(self):
        self.assertEqual(bench.main(["plan", *self.options]), 0)
        self.assertEqual(json.loads(self.stdout.getvalue())["lightpanda_sha256"], bench.LP_SHA256)
        self.host.assert_not_called()
        self.binaries.assert_not_called()
        self.assertEqual(bench.main(["check", *self.options]), 0)
        self.host.assert_called_once()
        self.binaries.assert_called_once()
        self.run.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_no_launch_without_attestation_or_valid_host(self):
        with self.assertRaises(SystemExit):
            bench.main(["run", *self.options])
        with patch.object(bench, "workload_digest", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "frozen"):
                bench.main(self.launch)
        self.host.assert_not_called()
        self.host.side_effect = ValueError("VM")
        with self.assertRaisesRegex(ValueError, "VM"):
            bench.main(self.launch)
        self.run.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_smoke_gates_comparison_and_preserves_logs(self):
        self.run.return_value = CompletedProcess([], 5)
        self.assertEqual(bench.main(self.launch), 5)
        self.run.assert_called_once()
        self.assertTrue((self.out / "smoke.log").exists())
        self.assertFalse((self.out / "compare.log").exists())
        with self.assertRaisesRegex(ValueError, "unused"):
            bench.main(self.launch)
        self.run.assert_called_once()

    def test_success_requires_both_phases(self):
        self.run.return_value = CompletedProcess([], 0)
        self.assertEqual(bench.main(self.launch), 0)
        self.assertEqual(self.run.call_count, 2)
        self.assertTrue((self.out / "compare.log").exists())

    def test_runs_frozen_harness_and_propagates_comparison_failure(self):
        self.run.side_effect = [CompletedProcess([], 0), CompletedProcess([], 1)]
        self.assertEqual(bench.main(self.launch), 1)
        manifest = json.loads((self.out / "host.json").read_text())
        self.assertTrue(manifest["exclusive_host_attested"])
        self.assertEqual(self.run.call_count, 2)
        for call, mode in zip(self.run.call_args_list, ("smoke", "compare")):
            self.assertEqual(call.kwargs["cwd"], bench.ROOT)
            self.assertEqual(call.args[0], manifest["commands"][mode])
            self.assertEqual(call.args[0], [
                sys.executable, "-B", "benchmarks/run.py", mode,
                "--dashdom", str(bench.ROOT / "target/release/dashdom"),
                "--lightpanda", str(bench.ROOT / "target/lightpanda"),
                "--out", str(self.out / mode)])


if __name__ == "__main__":
    unittest.main()
