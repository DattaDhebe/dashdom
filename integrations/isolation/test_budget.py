"""Check native worker budget handling without changing host resource limits."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_worker
import linux_sandbox
import report
from worker_budget import Budget, resolve_budget


class BudgetTests(unittest.TestCase):
    def test_default_and_partial_overrides(self):
        self.assertIsNone(resolve_budget())
        for mode in ("windows_job", "linux_sandbox", "isolated_reads"):
            memory = 768 if mode == "windows_job" else 1024
            with self.subTest(mode=mode):
                options = {mode: True}
                self.assertEqual(resolve_budget(**options), Budget(120, memory))
                self.assertEqual(resolve_budget(**options, cpu_seconds=1), Budget(1, memory))
                self.assertEqual(resolve_budget(**options, memory_mib=64), Budget(120, 64))
                self.assertEqual(resolve_budget(**options, cpu_seconds=120, memory_mib=memory),
                                 Budget(120, memory))
        self.assertEqual(resolve_budget(linux_sandbox=True, isolated_reads=True, memory_mib=512),
                         Budget(120, 512))

    def test_nonintegers_and_weaker_or_invalid_limits_fail(self):
        for mode in ("windows_job", "linux_sandbox", "isolated_reads"):
            memory = 768 if mode == "windows_job" else 1024
            for key, invalid in (("cpu_seconds", (-1, 0, 121, True, "1", 1.5)),
                                 ("memory_mib", (0, 63, memory + 1, False, "256", 512.0))):
                for value in invalid:
                    with self.subTest(mode=mode, key=key, value=value), self.assertRaises(ValueError):
                        resolve_budget(**{mode: True, key: value})
        for other in ("linux_sandbox", "isolated_reads"):
            with self.assertRaises(ValueError):
                resolve_budget(windows_job=True, **{other: True})

    def test_unsupported_modes_never_allocate_or_spawn(self):
        with (patch.object(isolated_worker, "SLOTS", iter(())),
              patch.object(isolated_worker.subprocess, "Popen") as start):
            for options in ({}, dict(image="trusted:local"), dict(windows_job=True), dict(linux_sandbox=True)):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    isolated_worker.Worker("unused", cpu_seconds=121, **options)
            for options in ({}, dict(image="trusted:local")):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    isolated_worker.Worker("unused", memory_mib=512, **options)
            start.assert_not_called()

    def test_report_arguments_and_incompatible_policy_fail_before_start(self):
        flags = ["--dashdom", "unused", "--cpu-seconds", "20", "--memory-mib", "256"]
        args = report.options(flags)
        self.assertEqual((args.cpu_seconds, args.memory_mib), (20, 256))
        for option in ("--cpu-seconds", "--memory-mib"):
            for extra in ([option, "10"], [option, "1.5"]):
                with self.assertRaises(ValueError):
                    report.options(flags + extra)
        with patch.object(report, "Worker") as start:
            self.assertEqual(report.measure(args.dashdom, "native", cpu_seconds=args.cpu_seconds)["error"],
                             "invalid-arguments")
            start.assert_not_called()

    def test_linux_broker_options_stop_at_launcher(self):
        binary = str(Path(__file__).resolve())
        for isolated, overrides in ((False, {}), (False, {"memory_mib": 384}), (True, {"cpu_seconds": 30})):
            with (self.subTest(isolated=isolated, overrides=overrides),
                  patch.object(sys, "platform", "linux"),
                  patch.object(isolated_worker.shutil, "which", return_value=binary),
                  patch.object(isolated_worker.subprocess, "Popen", side_effect=OSError("mock launch")) as start):
                with self.assertRaisesRegex(OSError, "mock launch"):
                    isolated_worker.Worker(binary, linux_sandbox=not isolated, isolated_reads=isolated, **overrides)
                command = start.call_args.args[0]
                self.assertEqual(Path(command[4]).name, "linux_sandbox.py")
                with (patch.object(linux_sandbox, "confine") as confine,
                      patch.object(linux_sandbox.os, "execv") as execute):
                    linux_sandbox.launch(command[5:])
                expected = resolve_budget(linux_sandbox=True, **overrides) if overrides else None
                confine.assert_called_once_with(binary, isolated_worker.os.getpid(), isolated_reads=isolated,
                                                cpu_seconds=expected.cpu_seconds if expected else None,
                                                memory_mib=expected.memory_mib if expected else None)
                flags = ["--https-only"] if isolated else []
                execute.assert_called_once_with(binary, [binary, *flags, "mcp"])

    def test_linux_verifies_lower_ceiling_and_preserves_inherited_limits(self):
        limits = {"cpu": (10, 120), "memory": (-1, -1), "files": (-1, 90), "size": (-1, -1), "core": (0, 0)}
        api = SimpleNamespace(RLIMIT_CORE="core", RLIMIT_FSIZE="size", RLIMIT_AS="memory",
                              RLIMIT_NOFILE="files", RLIMIT_CPU="cpu", RLIM_INFINITY=-1,
                              getrlimit=limits.__getitem__, setrlimit=limits.__setitem__)
        budget = resolve_budget(linux_sandbox=True, cpu_seconds=30, memory_mib=384)
        linux_sandbox._limit_resources(api, budget)
        self.assertEqual(limits, dict(cpu=(10, 10), memory=(384 * 1024 ** 2,) * 2, files=(90, 90),
                                      size=(0, 0), core=(0, 0)))
        limits["memory"] = (-1, -1)
        api.setrlimit = Mock()
        with self.assertRaisesRegex(RuntimeError, "resource limit"):
            linux_sandbox._limit_resources(api, budget)


if __name__ == "__main__":
    unittest.main()
