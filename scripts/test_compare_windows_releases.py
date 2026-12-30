"""Exercise release identity checks using isolated synthetic package fields."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_windows_releases import RESULTS, identity


class ReleaseIdentityTests(unittest.TestCase):
    def setUp(self):
        folder = RESULTS / "v1.7.0"
        self.package = json.loads((folder / "packages.json").read_bytes())
        self.hosted = json.loads((folder / "hosted.json").read_bytes())
        digest = self.package["executables"]["win32-x64"]
        self.timing = json.loads((RESULTS / "engine-4275478/timing/report.json").read_bytes())
        self.session = json.loads((RESULTS / "engine-4275478/sessions-windows.json").read_bytes())
        self.timing["browsers"]["dashdom"].update(version="1.7.0", sha256=digest)
        self.session.update(version="1.7.0", executable_sha256=digest)

    def check(self):
        identity("v1.7.0", self.package, self.hosted, self.timing, self.session)

    def test_matched_fields(self):
        self.check()

    def test_failed_session_is_not_a_match(self):
        for key, value in [("clean_exit", False), ("verified_requests", 29),
                           ("executable_sha256", "1" * 64), ("version", "1.6.0")]:
            with self.subTest(key=key):
                original = self.session[key]
                self.session[key] = value
                with self.assertRaises(ValueError):
                    self.check()
                self.session[key] = original

    def test_timing_cannot_substitute_a_different_build_or_smoke_test(self):
        for changes in (dict(measured_blocks=4), dict(tasks_per_block=5),
                        dict(browsers={"dashdom": dict(version="1.7.0", sha256="f" * 64)})):
            with self.subTest(fields=tuple(changes)), self.assertRaises(ValueError):
                identity("v1.7.0", self.package, self.hosted, {**self.timing, **changes}, self.session)
        self.timing["results"]["firefox"]["correct"] -= 1
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_publishing_run_or_native_file(self):
        original = deepcopy(self.package)
        self.package["executables"]["win32-x64"] = "e" * 64
        with self.assertRaisesRegex(ValueError, "ZIP and runner"):
            self.check()
        self.package = original
        self.package["workflow"] += "0"
        with self.assertRaisesRegex(ValueError, "Hosted release"):
            self.check()


if __name__ == "__main__":
    unittest.main()
