"""Exercise dispatch decisions with fake hardware. Run from a DashDOM checkout."""

from contextlib import chdir, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.dict(os.environ, DASHDOM_REV="a" * 40, GITHUB_RUN_ID="123",
                                     GITHUB_RUN_ATTEMPT="1", GITHUB_SERVER_URL="https://github.com",
                                     GITHUB_REPOSITORY="example/dashboard", GITHUB_STEP_SUMMARY="summary"))
        self.host = self.enterContext(patch.object(benchmark.dedicated_linux, "check_host"))
        self.host.return_value = dict(cpu="AMD Ryzen 9 9950X 16-Core Processor",
                                      limits={"cpu.max": "200000 100000", "memory.max": "2147483648"})
        self.launch = self.enterContext(patch.object(benchmark.dedicated_linux, "main", return_value=0))

    def test_probe_never_launches_either_browser(self):
        self.assertEqual(benchmark.main(["probe"]), 0)
        self.host.assert_called_once_with()
        self.launch.assert_not_called()

    def test_no_measurement_if_host_or_scope_changes(self):
        for field, value in (("cpu.max", "100000 100000"), ("memory.max", "1073741824")):
            with patch.dict(self.host.return_value["limits"], {field: value}):
                with self.assertRaisesRegex(ValueError, "CPUQuota"):
                    benchmark.main(["compare-exclusive"])
        self.host.return_value["cpu"] = "other processor"
        with self.assertRaisesRegex(ValueError, "9950X"):
            benchmark.main(["compare-exclusive"])
        self.host.side_effect = ValueError("VM or container")
        with self.assertRaisesRegex(ValueError, "VM or container"):
            benchmark.main(["compare-exclusive"])
        self.launch.assert_not_called()

    def test_failed_build_check_stops_comparison(self):
        self.launch.return_value = 1
        self.assertEqual(benchmark.main(["compare-exclusive"]), 1)
        self.launch.assert_called_once_with(["check", "--build-record", "target/dedicated-build.json"])

    def test_run_once_with_same_record_and_preserve_exit_code(self):
        self.launch.side_effect = [0, 1]
        self.assertEqual(benchmark.main(["compare-exclusive"]), 1)
        record = ["--build-record", "target/dedicated-build.json"]
        self.assertEqual(self.launch.call_args_list, [
            call(["check", *record]), call(["run", "--exclusive-host", *record])])

    def test_replay_requires_a_unique_saved_digest_and_build(self):
        line = "Evidence index SHA-256  " + "c" * 64 + "\n"
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path("target").mkdir()
            log = Path("target/paired.log")
            for contents in ("smoke failed", line * 2, line.upper()):
                log.write_text(contents, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "exactly one"):
                    benchmark.main(["verify"])
            self.launch.assert_not_called()
            log.write_text(line + "compare failed\n", encoding="utf-8")
            self.launch.return_value = 1
            self.assertEqual(benchmark.main(["verify"]), 1)
            self.launch.assert_called_once_with(["verify", "--require-build", "--index-sha256", "c" * 64])
            self.assertIn("c" * 64, Path("summary").read_text(encoding="utf-8"))
            self.host.assert_not_called()


if __name__ == "__main__":
    unittest.main()
