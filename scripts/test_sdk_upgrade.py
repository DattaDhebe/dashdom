"""Test the published SDK workflow without downloading or installing files."""
import json
import re
import tomllib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk_upgrade as upgrade


class GuideTests(unittest.TestCase):
    def test_example_uses_the_two_published_versions_in_order(self):
        root = upgrade.ROOT
        text = (root / "docs/CLIENTS.md").read_text(encoding="utf-8")
        command, = [line for line in text.splitlines() if line.startswith(
            "python -B scripts/check_installed_sdk.py --published ") and "--previous-record " in line]
        pair = re.fullmatch(
            r"python -B scripts/check_installed_sdk\.py --published downloads "
            r"--record docs/results/v(\d+\.\d+\.\d+)/packages\.json "
            r"--previous-record docs/results/v(\d+\.\d+\.\d+)/packages\.json", command)
        self.assertIsNotNone(pair)
        current, previous = pair.groups()
        self.assertLess(upgrade.release_version(previous), upgrade.release_version(current))
        # Before the release files exist, the guide can refer to the last published pair.
        version = tomllib.loads((root / "Cargo.toml").read_text(encoding="utf-8"))["package"]["version"]
        if (root / "docs/results" / f"v{version}" / "packages.json").exists():
            old, new = upgrade.plan(root, "linux-x64")
            self.assertEqual((previous, current), (old[0], new[0]))
            sdk = (root / "integrations/clients/README.md").read_text(encoding="utf-8")
            self.assertIn(f"dashdom=={version}\n", sdk)
            self.assertIn(f"./dist/dashdom-{version}.tgz\n", sdk)


class PlanTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "Cargo.toml").write_text('[package]\nversion = "1.10.0"\n')
        for v in ("1.5.0", "1.6.0", "1.9.0", "1.10.0-rc1", "1.10.0",
                  "2.0.0", "2.0.1-rc1", "2.0.1", "2.0.2"):
            folder = self.root / "docs/results" / ("v" + v)
            folder.mkdir(parents=True)
            assets = [f"dashdom-{v}.tgz", *(f"dashdom-{v}-py3-none-{tag}.whl" for tag in upgrade.TAGS.values())]
            report = dict(version=v, assets=dict.fromkeys(assets, "0" * 64),
                          executables=dict.fromkeys(upgrade.TAGS, "0" * 64))
            (folder / "packages.json").write_text(json.dumps(report))

    def test_numeric_versions_and_only_the_requested_platform(self):
        for host, tag in upgrade.TAGS.items():
            old, new = upgrade.plan(self.root, host)
            self.assertEqual((old[0], new[0]), ("1.9.0", "1.10.0"))
            self.assertEqual(new[2], [f"dashdom-1.10.0-py3-none-{tag}.whl", "dashdom-1.10.0.tgz"])

    def test_patch_upgrade_excludes_candidates_and_later_packages(self):
        (self.root / "Cargo.toml").write_text('[package]\nversion = "2.0.1"\n')
        for host, tag in upgrade.TAGS.items():
            with self.subTest(platform=host):
                previous, current = upgrade.plan(self.root, host)
                self.assertEqual((previous[0], current[0]), ("2.0.0", "2.0.1"))
                for version, _, files in (previous, current):
                    self.assertEqual(files, [f"dashdom-{version}-py3-none-{tag}.whl",
                                             f"dashdom-{version}.tgz"])

    def test_incomplete_report_or_missing_current_release_is_an_error(self):
        path = self.root / "docs/results/v1.10.0/packages.json"
        path.write_text(json.dumps(dict(version="1.10.0", executables={}, assets={})))
        with self.assertRaises(ValueError):
            upgrade.plan(self.root, "linux-x64")
        path.unlink()
        with self.assertRaises(ValueError):
            upgrade.plan(self.root, "linux-x64")

    def test_download_and_installer_are_separate_steps(self):
        for mode in ("--download", "--verify"):
            with patch.object(upgrade, "ROOT", self.root), patch.object(upgrade.subprocess, "run") as run, \
                    patch.object(sys, "argv", ["sdk_upgrade.py", "--platform", "win32-x64", mode, "downloads"]):
                upgrade.main()
                commands = [call.args[0] for call in run.call_args_list]
                if mode == "--download":
                    self.assertEqual([cmd[3] for cmd in commands], ["v1.9.0", "v1.10.0"])
                    self.assertTrue(all(cmd[:3] == ["gh", "release", "download"] for cmd in commands))
                else:
                    self.assertEqual(len(commands), 1)
                    self.assertEqual(Path(commands[0][2]).name, "check_installed_sdk.py")
                    self.assertEqual(Path(commands[0][-1]).parent.name, "v1.9.0")


if __name__ == "__main__":
    unittest.main()
