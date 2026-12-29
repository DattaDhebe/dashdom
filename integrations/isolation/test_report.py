"""Offline checks for the standalone native worker report."""

import argparse
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import report

BINARY = None
WINDOWS_JOB = LINUX_SANDBOX = MACOS_LIMITS = False
WINDOWS_LIMITS = dict(job_member=True, kill_on_job_close=True, active_processes_max=1,
                      user_cpu_seconds=120, process_commit_bytes=768 * 1024 ** 2)
LINUX_CAPS = dict(cpu_seconds=120, open_files=256, address_space_bytes=1024 ** 3,
                  core_bytes=0, file_size_bytes=0)


def execute(*args):
    child = subprocess.run([sys.executable, "-I", "-B", report.__file__, *args],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=35)
    if child.stderr or len(child.stdout) > 2048 or len(child.stdout.splitlines()) != 1:
        raise AssertionError("Expected one bounded JSON frame and no additional output")
    result = json.loads(child.stdout)
    if child.returncode != (0 if result["ok"] else 1):
        raise AssertionError("Report exit status mismatch")
    return result


class ReportTests(unittest.TestCase):
    def test_bad_arguments_and_missing_binary_omit_paths(self):
        with TemporaryDirectory() as folder:
            missing = str(Path(folder) / "private-name")
            for flags in (["--windows-job", "--linux-sandbox"], ["--image", missing],
                          ["--allow-private-network"], ["--windows"], []):
                with self.subTest(flags=flags[:1]):
                    self.assertEqual(execute("--dashdom", missing, *flags),
                                     dict(schema=1, ok=False, error="invalid-arguments" if flags else "startup-failed"))

    def test_output_is_bounded_even_if_new_fields_are_added(self):
        with (patch.object(report, "measure", return_value={"detail": "private" * 500}),
              redirect_stdout(StringIO()) as out):
            self.assertEqual(report.main(["--dashdom", "unused"]), 1)
        self.assertEqual(json.loads(out.getvalue()), dict(schema=1, ok=False, error="report-too-large"))

    def test_unavailable_backend_never_falls_back(self):
        with patch.object(report, "Worker") as start:
            for system in ("win32", "linux", "darwin"):
                for mode, expected in report.MODES.items():
                    if system != expected:
                        with self.subTest(system=system, mode=mode), patch.object(sys, "platform", system):
                            self.assertEqual(report.measure(Path(__file__), mode)["error"], "unsupported-mode")
            start.assert_not_called()

    def test_worker_failures_discard_partial_data_and_always_close(self):
        with TemporaryDirectory() as folder, patch.object(report, "Worker") as start, \
                patch.object(sys, "platform", "win32"), patch.object(report, "architecture", return_value="x64"):
            worker = start.return_value
            worker.folder.name = str(Path(folder) / "private-marker")
            worker._proc.poll.return_value = None
            worker._proc.returncode = 0
            worker._proc.stdin.closed = worker._proc.stdout.closed = True
            worker._thread.is_alive.return_value = False
            worker._proc.args = ["private-marker", "mcp"]
            worker.container = worker._job = None
            worker.isolated_reads = False
            worker.tools = [{"name": "private-marker"}]

            def check(stage):
                start.reset_mock()
                result = report.measure(Path(__file__), "windows-job")
                self.assertEqual(result, dict(schema=1, ok=False, error=stage))
                start.assert_called_once_with(Path(__file__).resolve(), windows_job=True,
                                              linux_sandbox=False, isolated_reads=False, macos_limits=False,
                                              cpu_seconds=None, memory_mib=None)
                worker.close.assert_called_once_with()

            check("discovery-failed")
            worker.tools.append({"name": "dashdom_navigate"})
            with patch.object(report, "windows_policy", side_effect=ValueError("private-marker")):
                check("policy-unverified")
            with patch.object(report, "windows_policy", return_value=WINDOWS_LIMITS), \
                    patch.object(report, "windows_usage", side_effect=OSError("private-marker")):
                check("usage-unavailable")
                worker._proc.returncode = 1
                check("cleanup-failed")
                worker._proc.returncode = 0
                worker.folder.name = folder
                check("cleanup-failed")

    def test_windows_checks_membership_flags_and_returned_limits(self):
        worker = Mock()
        job = worker._job
        job.contains.return_value = True
        limits = job.limits.return_value
        limits.ProcessMemoryLimit = 768 * 1024 ** 2
        basic = limits.BasicLimitInformation
        basic.LimitFlags = 0x210A
        basic.ActiveProcessLimit = 1
        basic.PerProcessUserTimeLimit = 1_200_000_000
        api = SimpleNamespace(FLAGS=0x210A)
        default = report.resolve_budget(windows_job=True)
        with patch.dict(sys.modules, windows_job=api):
            self.assertEqual(report.windows_policy(worker, default), WINDOWS_LIMITS)
            for lower in (dict(cpu_seconds=30), dict(memory_mib=512)):
                with self.assertRaises(ValueError):
                    report.windows_policy(worker, report.resolve_budget(windows_job=True, **lower))
            for obj, field, value in ((job.contains, "return_value", False), (basic, "LimitFlags", 0x10A),
                                      (basic, "ActiveProcessLimit", 2), (basic, "PerProcessUserTimeLimit", 0),
                                      (limits, "ProcessMemoryLimit", 0)):
                with self.subTest(field=field), patch.object(obj, field, value), self.assertRaises(ValueError):
                    report.windows_policy(worker, default)

    def test_custom_budget_reports_confirmed_kernel_values(self):
        usage = dict(scope="through-discovery", user_cpu_us=2, system_cpu_us=1, peak_working_set_bytes=4096)
        with (TemporaryDirectory() as folder, patch.object(report, "Worker") as start,
              patch.object(sys, "platform", "win32"), patch.object(report, "architecture", return_value="x64"),
              patch.dict(sys.modules, windows_job=SimpleNamespace(FLAGS=0x210A)),
              patch.object(report, "windows_usage", return_value=usage)):
            worker = start.return_value
            worker.folder.name = str(Path(folder) / "released")
            worker._proc.poll.return_value = None
            worker._proc.returncode = 0
            worker._proc.stdin.closed = worker._proc.stdout.closed = True
            worker._thread.is_alive.return_value = False
            worker._proc.args = ["worker", "mcp"]
            worker.container = None
            worker.isolated_reads = False
            worker.tools = [{"name": "dashdom_navigate"}]
            job = worker._job
            job.handle = 1
            worker.close.side_effect = lambda: setattr(job, "handle", None)
            job.contains.return_value = True
            limits = job.limits.return_value
            limits.ProcessMemoryLimit = 512 * 1024 ** 2
            limits.BasicLimitInformation = SimpleNamespace(
                LimitFlags=0x210A, ActiveProcessLimit=1, PerProcessUserTimeLimit=300_000_000)
            result = report.measure(Path(__file__), "windows-job", cpu_seconds=30, memory_mib=512)
            self.assertTrue(result["ok"])
            self.assertEqual(result["requested"], dict(cpu_seconds=30, memory_mib=512))
            self.assertEqual(result["verified"], dict(WINDOWS_LIMITS, user_cpu_seconds=30,
                                                      process_commit_bytes=512 * 1024 ** 2))
            worker.close.assert_called_once_with()

    def test_linux_preserves_stricter_limits_and_requires_all_counters(self):
        api = SimpleNamespace(RLIMIT_AS="address_space_bytes", RLIMIT_CPU="cpu_seconds",
                              RLIMIT_NOFILE="open_files", RLIMIT_FSIZE="file_size_bytes", RLIMIT_CORE="core_bytes")
        caps = dict(LINUX_CAPS, open_files=128)
        api.prlimit = lambda pid, which: (caps[which], caps[which])
        worker = Mock()
        worker._proc.args = ["python", "-I", "-B", "-S", "linux_sandbox.py", "42", "dashdom", "mcp"]
        with patch.dict(sys.modules, resource=api), patch.object(
                report.os, "sched_getaffinity", create=True, return_value={0}) as affinity:
            def read(status=b"NoNewPrivs:\t1\nSeccomp:\t2\n", isolated=False, **overrides):
                with patch.object(Path, "open", return_value=BytesIO(status)):
                    budget = report.resolve_budget(linux_sandbox=True, **overrides)
                    return report.linux_policy(worker, isolated, budget)

            self.assertEqual(read(), dict(caps, no_new_privs=True, seccomp_filter=True, affinity_cpus=1))
            for lower in (dict(cpu_seconds=30), dict(memory_mib=512)):
                with self.assertRaises(ValueError):
                    read(**lower)
            for status in (b"NoNewPrivs:\t0\nSeccomp:\t2", b"NoNewPrivs:\t1\nSeccomp:\t1", b"x" * 65537):
                with self.assertRaises(ValueError):
                    read(status)
            with self.assertRaises(ValueError):
                read(isolated=True)
            worker._proc.args.insert(-1, "--https-only")
            self.assertTrue(read(isolated=True)["seccomp_filter"])
            for field, maximum in LINUX_CAPS.items():
                with self.subTest(field=field), patch.dict(caps, {field: maximum + 1}), self.assertRaises(ValueError):
                    read(isolated=True)
            affinity.return_value = {0, 1, 2}
            with self.assertRaises(ValueError):
                read(isolated=True)

    def test_macos_and_linux_peak_units_and_prior_child_guard(self):
        resource = Mock()
        resource.getrusage.return_value = SimpleNamespace(ru_maxrss=8192, ru_utime=0.25, ru_stime=0.125)
        with patch.dict(sys.modules, resource=resource), patch.object(report, "Worker") as start, \
                patch.object(report, "architecture", return_value="arm64"):
            for system, expected in (("darwin", 8192), ("linux", 8192 * 1024)):
                with patch.object(sys, "platform", system):
                    self.assertEqual(report.unix_usage(), dict(scope="through-shutdown", peak_resident_bytes=expected,
                                                              user_cpu_us=250000, system_cpu_us=125000))
                    self.assertEqual(report.measure(Path(__file__), "native")["error"], "prior-child-usage")
            start.assert_not_called()


class LocalWorkers(unittest.TestCase):
    def check(self, mode, *, reduced=False):
        if not BINARY:
            self.skipTest("Supply --dashdom for real worker checks")
        flags = [] if mode == "native" else ["--" + mode]
        if reduced:
            requested = dict(cpu_seconds=30)
            flags.extend(["--cpu-seconds", "30"])
            if mode != "macos-limits":
                flags.extend(["--memory-mib", "512"])
                requested["memory_mib"] = 512
        result = execute("--dashdom", BINARY, *flags)
        if reduced:
            self.assertEqual(result.pop("requested", None), requested, result)
        self.assertEqual(result.keys(), {"schema", "ok", "mode", "arch", "os", "usage", "tools",
                                        "discovery_elapsed_us", "verified", "clean_shutdown"}, result)
        self.assertTrue(result["ok"] and result["clean_shutdown"])
        self.assertEqual(result["schema"], 1)
        self.assertEqual(result["mode"], mode)
        self.assertEqual(result["os"], report.HOSTS[sys.platform])
        if mode in ("linux-sandbox", "isolated-reads"):
            expected = {"x86_64": "x64", "aarch64": "arm64"}
            self.assertEqual(result["arch"], expected[os.uname().machine])
        else:
            self.assertIn(result["arch"], ("x64", "arm64", "other"))
        self.assertGreater(result["discovery_elapsed_us"], 0)
        if mode == "isolated-reads":
            self.assertEqual(result["tools"], 2)
        else:
            self.assertGreaterEqual(result["tools"], 22)
        usage = result["usage"]
        windows = sys.platform == "win32"
        peak = "peak_working_set_bytes" if windows else "peak_resident_bytes"
        self.assertEqual(usage.keys(), {"scope", "user_cpu_us", "system_cpu_us", peak})
        self.assertEqual(usage["scope"], "through-discovery" if windows else "through-shutdown")
        self.assertGreater(usage[peak], 0)
        self.assertGreaterEqual(min(usage["user_cpu_us"], usage["system_cpu_us"]), 0)
        self.assertNotIn(BINARY.name, json.dumps(result))
        return result["verified"]

    def test_plain_native_has_no_broker_quotas(self):
        self.assertEqual(self.check("native"), {})

    def test_windows_job(self):
        if not WINDOWS_JOB:
            self.skipTest("Supply --windows-job on Windows")
        self.assertEqual(self.check("windows-job"), WINDOWS_LIMITS)
        self.assertEqual(self.check("windows-job", reduced=True),
                         dict(WINDOWS_LIMITS, user_cpu_seconds=30, process_commit_bytes=512 * 1024 ** 2))

    def test_macos_limits(self):
        if not MACOS_LIMITS:
            self.skipTest("Supply --macos-limits on macOS")
        for reduced in (False, True):
            with self.subTest(reduced=reduced):
                actual = self.check("macos-limits", reduced=reduced)
                self.assertEqual(actual.pop("source"), "launcher-before-exec")
                self.assertIn(actual.pop("cpu_seconds"), range(1, 31 if reduced else 121))
                self.assertIn(actual.pop("open_files"), range(1, 257))
                self.assertEqual(actual, dict(file_size_bytes=0, core_bytes=0))

    def test_linux_and_isolated_read(self):
        if not LINUX_SANDBOX:
            self.skipTest("Supply --linux-sandbox on Linux")
        for mode, reduced in (("linux-sandbox", False), ("linux-sandbox", True),
                              ("isolated-reads", False), ("isolated-reads", True)):
            with self.subTest(mode=mode, reduced=reduced):
                verified = self.check(mode, reduced=reduced)
                self.assertIs(verified.pop("no_new_privs"), True)
                self.assertIs(verified.pop("seccomp_filter"), True)
                self.assertIn(verified.pop("affinity_cpus"), (1, 2))
                self.assertEqual(verified.keys(), LINUX_CAPS.keys())
                caps = dict(LINUX_CAPS, cpu_seconds=30, address_space_bytes=512 * 1024 ** 2) if reduced else LINUX_CAPS
                for name, maximum in caps.items():
                    self.assertIn(verified[name], range(maximum + 1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    parser.add_argument("--windows-job", action="store_true")
    parser.add_argument("--linux-sandbox", action="store_true")
    parser.add_argument("--macos-limits", action="store_true")
    args, rest = parser.parse_known_args()
    BINARY, WINDOWS_JOB, LINUX_SANDBOX = args.dashdom, args.windows_job, args.linux_sandbox
    MACOS_LIMITS = args.macos_limits
    if WINDOWS_JOB and (sys.platform != "win32" or not BINARY):
        parser.error("--windows-job requires --dashdom and Windows")
    if LINUX_SANDBOX and (sys.platform != "linux" or not BINARY):
        parser.error("--linux-sandbox requires --dashdom and Linux")
    if MACOS_LIMITS and (sys.platform != "darwin" or not BINARY):
        parser.error("--macos-limits requires --dashdom and macOS")
    unittest.main(argv=[sys.argv[0], *rest])
