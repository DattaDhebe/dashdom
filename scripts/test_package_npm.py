"""Offline packaging checks with tiny stand-ins for all five native releases."""

from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_npm import NOTICES, TARGETS, package, read_archives
from package_mcpb import package as package_mcpb


ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))["package"]["version"]
CLIENTS = ROOT / "integrations" / "clients"


class NpmPackageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=ROOT / "scripts")
        self.addCleanup(folder.cleanup)
        self.dist = Path(folder.name)
        for platform in TARGETS:
            self.fixture(platform)

    def fixture(self, platform, *, version=VERSION, extra=None, link=False, omit=None):
        windows = platform == "win32-x64"
        ext = "zip" if windows else "tar.gz"
        path = self.dist / f"dashdom-{version}-{TARGETS[platform]}.{ext}"
        binary = "dashdom.exe" if windows else "dashdom"
        entries = [(binary, platform.encode()), (NOTICES, b"licenses " + platform.encode()),
                   ("LICENSE", b"MIT"), ("README.md", b"Guide")]
        if extra:
            entries.append((extra, b"extra"))
        with zipfile.ZipFile(path, "w") if windows else tarfile.open(path, "w:gz") as archive:
            for name, data in entries:
                if name == omit:
                    continue
                if windows:
                    info = zipfile.ZipInfo(name)
                    if link and name == binary:
                        info.external_attr = 0o120777 << 16
                    archive.writestr(info, data)
                else:
                    info = tarfile.TarInfo(name)
                    if link and name == binary:
                        info.type = tarfile.SYMTYPE
                        info.linkname = "../outside"
                    else:
                        info.size = len(data)
                    archive.addfile(info, BytesIO(data))
        return path

    def test_complete_reproducible_package(self):
        path = package(self.dist, VERSION)
        self.assertEqual(path.name, f"dashdom-{VERSION}.tgz")
        self.assertEqual(path.read_bytes(), package(self.dist, VERSION).read_bytes())
        with tarfile.open(path) as tar:
            self.assertTrue(all(m.isfile() and m.name.startswith("package/") for m in tar))
            metadata = json.load(tar.extractfile("package/package.json"))
            self.assertEqual(metadata["name"], "dashdom")
            self.assertEqual(metadata["version"], VERSION)
            self.assertEqual(metadata["mcpName"], "io.github.DattaDhebe/dashdom")
            self.assertEqual(metadata["bin"], {"dashdom": "bin/dashdom.cjs"})
            self.assertFalse({"dependencies", "scripts"} & metadata.keys())
            self.assertEqual(tar.getmember("package/bin/dashdom.cjs").mode, 0o755)
            self.assertIn(b"MIT License", tar.extractfile("package/LICENSE").read())
            self.assertTrue(tar.extractfile("package/README.md").read())
            for platform in ("linux-x64", "linux-arm64", "darwin-x64", "darwin-arm64", "win32-x64"):
                prefix = "package/native/" + platform + "/"
                exe = prefix + ("dashdom.exe" if platform == "win32-x64" else "dashdom")
                self.assertEqual(tar.getmember(exe).mode, 0o755)
                self.assertEqual(tar.extractfile(exe).read(), platform.encode())
                self.assertEqual(tar.extractfile(prefix + NOTICES).read(), b"licenses " + platform.encode())

    def fixture_package(self, version):
        for platform in TARGETS:
            self.fixture(platform, version=version)
        return package(self.dist, version)

    def test_descriptions_follow_the_release_and_preserve_package_contents(self):
        original = "Standalone headless browser with a JSON CLI and local MCP server"
        historical = ("A fast, lightweight browser engine for automation, crawling and AI agents. "
                      "JavaScript execution, no graphical rendering.")
        future = ("Run DashDOM locally from Node to extract a scripted page as JSON or Markdown, "
                  "or start the browser over stdio MCP.")
        for version, expected in (("0.6.0", original), ("0.7.0", historical),
                                  ("2.1.1", historical), ("2.1.2", future)):
            with self.subTest(version=version), tarfile.open(self.fixture_package(version)) as tar:
                manifest = json.load(tar.extractfile("package/package.json"))
                self.assertEqual(manifest["version"], version)
                self.assertEqual(manifest["description"], expected)
        with (tarfile.open(self.dist / "dashdom-2.1.1.tgz") as old,
              tarfile.open(self.dist / "dashdom-2.1.2.tgz") as new):
            self.assertEqual(len(new.getnames()), 17)
            self.assertEqual(old.getnames(), new.getnames())
            manifest = json.load(old.extractfile("package/package.json"))
            manifest.update(version="2.1.2", description=future)
            self.assertEqual(json.load(new.extractfile("package/package.json")), manifest)
            for name in new.getnames():
                self.assertEqual(old.getmember(name).mode, new.getmember(name).mode)
                if name != "package/package.json":
                    self.assertEqual(old.extractfile(name).read(), new.extractfile(name).read())

    def test_license_checkout_newlines_do_not_change_the_archive(self):
        version = "2.1.1"
        reference = self.fixture_package(version).read_bytes()
        clients = self.dist / "integrations/clients"
        clients.mkdir(parents=True)
        for name in ("dashdom.mjs", "dashdom.d.mts"):
            shutil.copyfile(CLIENTS / name, clients / name)
        license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        with patch("package_npm.ROOT", self.dist):
            for newline in ("\n", "\r\n"):
                with self.subTest(newline=newline):
                    (self.dist / "LICENSE").write_text(license_text, encoding="utf-8", newline=newline)
                    path = package(self.dist, version)
                    self.assertEqual(path.read_bytes(), reference)
                    with tarfile.open(path) as tar:
                        self.assertEqual(tar.extractfile("package/LICENSE").read(), license_text.encode())

    def test_pre_sdk_packages_remain_cli_only(self):
        for version in ("1.4.0", "1.6.9"):
            with self.subTest(version=version), tarfile.open(self.fixture_package(version)) as tar:
                self.assertEqual(len(tar.getnames()), 14)
                metadata = json.load(tar.extractfile("package/package.json"))
                self.assertFalse({"exports", "types", "main"} & metadata.keys())
                self.assertFalse(any(name.endswith((".mjs", ".mts")) for name in tar.getnames()))

    def test_sdk_package_layout(self):
        path = self.fixture_package("1.7.0")
        self.assertEqual(path.read_bytes(), package(self.dist, "1.7.0").read_bytes())
        with tarfile.open(path) as tar:
            self.assertEqual(len(tar.getnames()), 17)
            metadata = json.load(tar.extractfile("package/package.json"))
            self.assertEqual(metadata["types"], "./dashdom.d.mts")
            self.assertEqual(metadata["exports"], {
                ".": {"types": "./dashdom.d.mts", "import": "./index.mjs"}
            })
            self.assertEqual(metadata["bin"], {"dashdom": "bin/dashdom.cjs"})
            self.assertFalse({"dependencies", "scripts"} & metadata.keys())
            for name in ("dashdom.mjs", "dashdom.d.mts"):
                self.assertEqual(tar.extractfile("package/" + name).read(),
                                 (CLIENTS / name).read_text(encoding="utf-8").encode())

    def sdk_consumer(self):
        # Read the actual tarball into a clean Node resolution root. No npm,
        # registry access, lifecycle scripts or test dependencies are needed.
        target = self.dist / "node_modules" / "dashdom"
        target.mkdir(parents=True)
        with tarfile.open(self.fixture_package("1.7.0")) as tar:
            for name in ("package.json", "index.mjs", "dashdom.mjs", "dashdom.d.mts"):
                (target / name).write_bytes(tar.extractfile("package/" + name).read())

    @unittest.skipUnless(shutil.which("node"), "Node.js needed for SDK test")
    def test_source_and_packaged_sdk_launch(self):
        self.sdk_consumer()
        test = CLIENTS / "test_sdk.mjs"
        shutil.copyfile(test, self.dist / test.name)
        for args in ([str(test)], [test.name, "--package"]):
            subprocess.run(["node", *args], cwd=self.dist, check=True, timeout=15)

    @unittest.skipUnless(os.environ.get("DASHDOM_TSC"), "Set DASHDOM_TSC to typescript/bin/tsc")
    def test_source_and_packaged_types(self):
        self.sdk_consumer()
        source = CLIENTS / "test_sdk.mts"
        consumer = self.dist / source.name
        baseline = json.loads((ROOT / "scripts/v1_contract.json").read_bytes())
        checks = source.read_text(encoding="utf-8").replace('"./dashdom.mjs"', '"dashdom"')
        checks += f"\nconst supported: ToolName[] = {json.dumps(sorted(baseline))};\n"
        consumer.write_text(checks, encoding="utf-8")
        subprocess.run(["node", str(Path(os.environ["DASHDOM_TSC"]).resolve()), "--strict",
                        "--noEmit", "--target", "ES2022", "--module", "NodeNext",
                        "--moduleResolution", "NodeNext", str(source), str(consumer)],
                       cwd=self.dist, check=True, timeout=60)

    def test_mcp_bundle_matches_registry_metadata_and_native_builds(self):
        path = package_mcpb(self.dist, VERSION)
        metadata = json.loads((self.dist / "server.json").read_bytes())
        entry, = metadata["packages"]
        self.assertEqual(entry["fileSha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(entry["identifier"], metadata["repository"]["url"] +
                         f"/releases/download/v{VERSION}/{path.name}")
        self.assertEqual(entry["transport"], {"type": "stdio"})
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["version"], metadata["version"])
            server = manifest["server"]
            config = server["mcp_config"]
            self.assertEqual(config["command"], "${__dirname}/" + server["entry_point"])
            self.assertEqual(config["args"], ["mcp"])
            windows = config["platform_overrides"]["win32"]
            self.assertEqual(windows["command"], "${__dirname}/server/win32-x64/dashdom.exe")
            self.assertEqual(windows["args"], ["mcp"])
            self.assertIn(b"#!/bin/sh\n", archive.read(server["entry_point"]))
            for platform in TARGETS:
                directory = f"server/{platform}/"
                name = directory + ("dashdom.exe" if platform == "win32-x64" else "dashdom")
                self.assertEqual(archive.read(name), platform.encode())
                self.assertEqual(archive.getinfo(name).external_attr >> 16 & 0o777, 0o755)
                self.assertEqual(archive.read(directory + NOTICES), b"licenses " + platform.encode())

    def test_rejects_unexpected_members_before_writing(self):
        for platform, change in [
            ("linux-x64", {"extra": "../escape"}), ("linux-x64", {"extra": "dashdom"}),
            ("linux-x64", {"link": True}), ("win32-x64", {"extra": "dashdom.cmd"}),
            ("win32-x64", {"link": True}), ("win32-x64", {"omit": NOTICES}),
        ]:
            with self.subTest(platform=platform, change=change):
                self.fixture(platform, **change)
                with self.assertRaises(ValueError):
                    package(self.dist, VERSION)
                self.assertFalse((self.dist / f"dashdom-{VERSION}.tgz").exists())
                self.fixture(platform)

    def test_rejects_unexpected_version_missing_input_and_checksum_mismatch(self):
        for version in ("../outside", "0.1.1"):
            with self.assertRaises(ValueError):
                list(read_archives(self.dist, version))
        path = self.fixture("linux-x64")
        path.with_name(path.name + ".sha256").write_text("0" * 64 + "  " + path.name)
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            package(self.dist, VERSION)

    @unittest.skipUnless(shutil.which("node"), "Node.js needed for launcher test")
    def test_launcher_passes_arguments_stdio_and_exit_status(self):
        launcher = self.dist / "bin" / "dashdom.cjs"
        launcher.parent.mkdir()
        with tarfile.open(package(self.dist, VERSION)) as tar:
            launcher.write_bytes(tar.extractfile("package/bin/dashdom.cjs").read())
        # Use Node as the child in place of the native executable.
        driver = """
const cp = require('node:child_process');
const path = require('node:path');
const spawn = cp.spawn;
cp.spawn = (binary, args, options) => {
  const expected = path.join(path.dirname(process.argv[1]), '..', 'native',
    process.platform + '-' + process.arch, process.platform === 'win32' ? 'dashdom.exe' : 'dashdom');
  if (binary !== expected) throw Error('unexpected native path ' + binary);
  const probe = "console.log(JSON.stringify(process.argv.slice(1)));" +
    "process.stdin.pipe(process.stdout);console.error('diagnostic');process.exitCode = 23";
  return spawn(process.execPath, ['-e', probe, '--', ...args], options);
};
require(process.argv[1]);
"""
        args = ["mcp", "--example", "東京 with spaces & punctuation"]
        run = subprocess.run(["node", "-e", driver, str(launcher), *args], timeout=15,
                             input=b"sample input\n", capture_output=True)
        self.assertEqual(run.returncode, 23, run.stderr)
        first, second = run.stdout.splitlines()
        self.assertEqual(json.loads(first), args)
        self.assertEqual(second, b"sample input")
        self.assertEqual(run.stderr.strip(), b"diagnostic")


if __name__ == "__main__":
    unittest.main()
