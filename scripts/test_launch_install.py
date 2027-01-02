"""Offline installer checks. Run check_launch_install.py for the native consumer."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch_install as launch


class Install(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.file = self.root / "my fixture.html"
        self.file.write_bytes(b"<p>example</p>")
        self.env = dict(GITHUB_WORKSPACE=str(self.root), DASHDOM_FILE=self.file.name,
                        DASHDOM_SELECTOR="p", DASHDOM_EXPECTED="example",
                        DASHDOM_SECONDS="10", DASHDOM_SHA256="")

    def test_bounded_inputs(self):
        for name, values in {
            "FILE": ["../other.html", "https://example.com/", "/other.html", "NUL:report.html"],
            "SELECTOR": ["", "#result\n", "a" * 257],
            "EXPECTED": ["", "two\nlines", "e" * 513],
            "SECONDS": ["0", "31", "-1", "1.0", "1\n"],
            "SHA256": ["a", "z" * 64, "0" * 65],
        }.items():
            for value in values:
                with self.subTest(name=name, value=value), self.assertRaises(launch.Failure):
                    launch.inputs({**self.env, "DASHDOM_" + name: value})
        for seconds in (1, 9, 10, 29, 30):
            data = launch.inputs({**self.env, "DASHDOM_SECONDS": str(seconds)})
            self.assertEqual(data, (self.file.read_bytes(), "p", "example", seconds, ""))
        self.file.write_bytes(b"x" * (256 * 1024 + 1))
        with self.assertRaisesRegex(launch.Failure, "256 KiB"):
            launch.inputs(self.env)

    def test_platform_selection(self):
        for platform, cpu, key in (
            ("win32", "AMD64", "win32-x64"), ("darwin", "x86_64", "darwin-x64"),
            ("darwin", "arm64", "darwin-arm64"), ("linux", "x86_64", "linux-x64"),
            ("linux", "aarch64", "linux-arm64"),
        ):
            with patch.object(sys, "platform", platform), patch.object(launch.platform, "machine", return_value=cpu):
                self.assertEqual(launch.host(), key)
        with patch.object(sys, "platform", "win32"), patch.object(launch.platform, "machine", return_value="ARM64"):
            with self.assertRaisesRegex(launch.Failure, "No native"):
                launch.host()

    def test_wrong_checksum_cannot_override_pin(self):
        with patch.object(launch, "download") as download:
            with self.assertRaisesRegex(launch.Failure, "checksum mismatch"):
                launch.install(self.root, "linux-x64", checksum="0" * 64)
            download.assert_not_called()

    def test_corrupt_download_rejected_before_unpack(self):
        with patch.object(launch, "download", return_value=b"not the release"):
            for key in launch.TARGETS:
                with self.subTest(key=key), self.assertRaisesRegex(launch.Failure, "Refusing to unpack"):
                    launch.install(self.root, key)
        self.assertEqual(list(self.root.iterdir()), [self.file])

    def test_no_shell_or_page_output(self):
        selector = "a[data-value='$(echo hidden)']"
        with patch.object(launch.subprocess, "run") as process:
            process.return_value.returncode = 1
            process.return_value.stderr = b"::error::hidden"
            with self.assertRaises(launch.Failure) as error:
                launch.extract(self.root / "dashdom", "http://127.0.0.1:12345", selector, 3)
            command, = process.call_args.args
            options = process.call_args.kwargs
            self.assertEqual(command[1:], ["--allow-private-network", "--allow-origin",
                             "http://127.0.0.1:12345", "navigate", "http://127.0.0.1:12345/",
                             "--extract=" + selector])
            self.assertFalse(options.get("shell"))
            self.assertEqual(options["timeout"], 3)
            self.assertNotIn("GITHUB_TOKEN", options["env"])
            self.assertNotIn("hidden", str(error.exception))

    def test_release_links_and_commands(self):
        install, website, distribution = (
            (launch.ROOT / "docs" / name).read_text(encoding="utf-8")
            for name in ("INSTALL.md", "install.html", "DISTRIBUTION.md"))
        for target in launch.TARGETS:
            name = launch.archive_name(target)
            self.assertIn(f"{launch.RELEASE}/{name}", website)
            self.assertIn(name, launch.PINS["assets"])
            self.assertIn(target, launch.PINS["executables"])
        for text in (install, website, distribution):
            self.assertIn("v" + launch.VERSION, text)
            self.assertIn("setup --agent codex --current-exe", text)
            self.assertIn("--access browser", text)
            self.assertIn("results/launch/installs/", text)
        for text in (install, website.replace("\\\\", "\\")):
            self.assertIn(r".\dashdom.exe --version", text)
            self.assertIn("./dashdom --version", text)


if __name__ == "__main__":
    unittest.main()
