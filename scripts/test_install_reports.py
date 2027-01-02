"""Offline tests for stored install evidence and simulated artifact layouts."""
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_install_reports as reports


class InstallReports(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_stored_checks_without_network_or_processes(self):
        with patch("socket.socket.connect", side_effect=AssertionError), patch("subprocess.Popen", side_effect=AssertionError):
            reports.check()
            reports.check_recorded_hosted()

    def test_recorded_run_rejects_changed_reports_and_provenance(self):
        saved = self.root / "hosted"
        shutil.copytree(reports.SAVED / "hosted", saved)
        file = saved / "53204738666/native-macos-15/native.json"
        file.write_bytes(file.read_bytes() + b" ")
        with self.assertRaisesRegex(reports.Failure, "recorded job"):
            reports.check_recorded_hosted(saved)
        manifest = saved / "manifest.json"
        manifest.write_bytes(manifest.read_bytes().replace(b"53204738666", b"53204738667"))
        with self.assertRaisesRegex(reports.Failure, "manifest changed"):
            reports.check_recorded_hosted(saved)

    def test_missing_extra_and_duplicate_reports(self):
        for path in reports.SAVED.glob("*.json"):
            shutil.copyfile(path, self.root / path.name)
        arm = self.root / "linux-arm64.json"
        arm.rename(self.root / "copy.json")
        with self.assertRaises(reports.Failure):
            reports.check(self.root)
        shutil.copyfile(self.root / "linux-x64.json", arm)
        with self.assertRaises(reports.Failure):
            reports.check(self.root)
        (self.root / "copy.json").unlink()
        with self.assertRaises(reports.Failure):
            reports.check(self.root)
        arm.write_bytes((reports.SAVED / arm.name).read_bytes() + b" ")
        with self.assertRaisesRegex(reports.Failure, "guest record"):
            reports.check(self.root)

    def test_check_actual_outcomes_and_types(self):
        changes = [
            ("version", "2.1.0"), ("release_commit", "a" * 40), ("source", "GitHub Releases"),
            ("executed_target", "linux-arm64"), ("architecture", "aarch64"), ("os", "macOS-15-x86_64"),
            ("completed_utc", "2026-01-01T17:59:00Z"), ("cli.scripts_on", "Loading"),
            ("cli.scripts_off", reports.ANSWER), ("reader.tools", True), ("reader.clean_exits", 1),
            ("reader.preview_applied", 1), ("reader.extraction", reports.ANSWER),
            ("browser.protocol", "other"), ("browser.tools", 1), ("browser.extraction", "Loading"),
            ("browser.clean_exits", 0), ("consumer.verified_path", False), ("consumer.outputs", ["matches=1"]),
            ("consumer.expected_failures", ["timed out"]), ("archives_verified.linux-x64.sha256", "0" * 64),
            ("archives_verified.linux-x64.executable_sha256", "a" * 64),
        ]
        for field, value in changes:
            row = reports.read(reports.SAVED / "linux-x64.json")
            child = row
            *path, key = field.split(".")
            for component in path:
                child = child[component]
            child[key] = value
            with self.subTest(field=field), self.assertRaises(reports.Failure):
                reports.validate(row, "linux-x64")
        windows = reports.read(reports.SAVED / "windows-x64.json")
        del windows["archives_verified"]["darwin-arm64"]
        with self.assertRaises(reports.Failure):
            reports.validate(windows, "win32-x64")

    def test_duplicate_field(self):
        path = self.root / "native.json"
        path.write_bytes(b'{"tools":0,"tools":22}')
        with self.assertRaisesRegex(reports.Failure, "Duplicate"):
            reports.read(path)

    def write_artifacts(self):
        # Synthetic reports are created only in a temporary directory.
        os_data = {"darwin-x64": ("macOS-15.7-x86_64-i386-64bit-Mach-O", "x86_64"),
                   "darwin-arm64": ("macOS-15.7-arm64-arm-64bit-Mach-O", "arm64")}
        windows = reports.read(reports.SAVED / "windows-x64.json")
        for runner, target in reports.RUNNERS.items():
            path = self.root / f"native-{runner}/native.json"
            path.parent.mkdir()
            if target.startswith("darwin-"):
                system, cpu = os_data[target]
                row = dict(windows, os=system, architecture=cpu, executed_target=target)
            else:
                row = reports.read(reports.SAVED / ("windows-x64.json" if target == "win32-x64" else target + ".json"))
            name = reports.release_archive_name(reports.VERSION, target)
            row.update(version=reports.VERSION, release_commit=reports.PINS["commit"],
                       archives_verified={target: {"file": name, "sha256": reports.PINS["assets"][name],
                                                   "executable_sha256": reports.PINS["executables"][target]}},
                       consumer={**row["consumer"], "outputs": [f"version={reports.VERSION}", "matches=1"]},
                       source="GitHub Releases",
                       completed_utc="2027-01-01T18:00:00Z")
            path.write_text(json.dumps(row), encoding="utf8")

    def test_hosted_matrix_requires_exact_runner_and_fresh_results(self):
        self.write_artifacts()
        with patch.object(reports, "datetime", wraps=reports.datetime) as clock:
            clock.now.return_value = reports.utc("2027-01-01T18:01:00Z")
            reports.check(hosted=self.root, since=reports.utc("2027-01-01T17:59:00Z"))
            with self.assertRaisesRegex(reports.Failure, "stale"):
                reports.check(hosted=self.root, since=reports.utc("2027-01-01T18:00:01Z"))
            path = self.root / "native-ubuntu-24.04-arm/native.json"
            current = json.loads(path.read_bytes())
            path.unlink()
            with self.assertRaisesRegex(reports.Failure, "five artifact folders"):
                reports.check(hosted=self.root)
            current["source"] = "local archives"
            path.write_text(json.dumps(current), encoding="utf8")
            with self.assertRaisesRegex(reports.Failure, "source"):
                reports.check(hosted=self.root)
            shutil.copyfile(self.root / "native-macos-15/native.json", path)
            with self.assertRaisesRegex(reports.Failure, "OS"):
                reports.check(hosted=self.root)


if __name__ == "__main__":
    unittest.main()
