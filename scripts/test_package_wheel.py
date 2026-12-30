"""Exercise wheel contents and installed SDK discovery using tiny offline fixtures."""

from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
from importlib import import_module
from io import BytesIO, StringIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import package_wheel as wheels


CLI = b"native stand-in\n"
SDK = "dashdom/__init__.py"
HANDSHAKE = (
    b'{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-11-25"}}\n'
    b'{"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"dashdom_navigate",'
    b'"inputSchema":{"properties":{"idle_ms":{}}}}]}}\n'
)


class Wheels(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(dir=HERE)))

    def wheel(self, platform, version="1.7.0"):
        with patch.object(wheels, "VERSION", version):
            return wheels.build_wheel(self.folder, platform, CLI, b"notices\n", b"license\n")

    def test_record_covers_client_and_native_payload_on_every_platform(self):
        client = (HERE.parent / "integrations/clients/dashdom.py").read_text(encoding="utf-8").encode()
        record = "dashdom-1.7.0.dist-info/RECORD"
        for platform, tag in wheels.TAGS.items():
            with self.subTest(platform=platform), ZipFile(self.wheel(platform)) as archive:
                self.assertTrue(archive.filename.endswith(f"-py3-none-{tag}.whl"))
                exe = "dashdom.exe" if platform == "win32-x64" else "dashdom"
                script = f"dashdom-1.7.0.data/scripts/{exe}"
                self.assertEqual(archive.read(script), CLI)
                self.assertEqual(archive.getinfo(script).external_attr >> 16, 0o100755)
                self.assertEqual(archive.read(SDK), client)
                rows = list(csv.reader(StringIO(archive.read(record).decode())))
                self.assertEqual([r[0] for r in rows], archive.namelist())
                self.assertEqual(len(rows), len(set(archive.namelist())))
                self.assertEqual(rows[-1], [record, "", ""])
                for path, digest, size in rows[:-1]:
                    blob = archive.read(path)
                    expected = urlsafe_b64encode(sha256(blob).digest()).decode().rstrip("=")
                    self.assertEqual((digest, size), ("sha256=" + expected, str(len(blob))))

    def test_older_pinned_releases_stay_cli_only(self):
        with ZipFile(self.wheel("linux-x64", "1.4.0")) as archive:
            self.assertNotIn(SDK, archive.namelist())
            self.assertNotIn(b"dashdom/__init__.py", archive.read("dashdom-1.4.0.dist-info/RECORD"))
            self.assertNotIn(b"import DashDOM", archive.read("dashdom-1.4.0.dist-info/METADATA"))

    def test_installed_import_launches_only_its_own_recorded_executable(self):
        for platform in ("linux-x64", "win32-x64"):
            windows = platform == "win32-x64"
            env = self.folder / (platform + " environment")
            site = env / ("Lib/site-packages" if windows else "lib/python3.11/site-packages")
            exe = env / ("Scripts/dashdom.exe" if windows else "bin/dashdom")
            # Simulate pip's scripts relocation and its installed RECORD, even
            # on hosts without pip or a matching native wheel tag.
            with ZipFile(self.wheel(platform)) as archive:
                archive.extractall(site)
            script = Path("dashdom-1.7.0.data/scripts") / exe.name
            exe.parent.mkdir()
            (site / script).rename(exe)
            record = site / "dashdom-1.7.0.dist-info/RECORD"
            relative = Path(os.path.relpath(exe, site)).as_posix()
            record.write_text(record.read_text().replace(script.as_posix(), relative), encoding="utf-8")
            with (self.subTest(platform=platform), patch.dict(sys.modules),
                  patch.object(sys, "path", [str(site), *sys.path])):
                sys.modules.pop("dashdom", None)
                sdk = import_module("dashdom")
                self.assertEqual(Path(sdk.__file__).resolve(), site / SDK)
                sdk.os = SimpleNamespace(name="nt" if windows else "posix", fspath=os.fspath)
                child = Mock(stdin=BytesIO(), stdout=BytesIO(HANDSHAKE))
                with patch.object(sdk, "Popen", return_value=child) as spawn:
                    with sdk.DashDOM(https_only=True, allow_origins=["https://example.org"]) as client:
                        self.assertIsInstance(client.tab(), sdk.Tab)
                    spawn.assert_called_once_with(
                        [str(exe), "--https-only", "--allow-origin", "https://example.org", "mcp"],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, shell=False)
                # A missing installation cannot silently launch some other
                # process from PATH. An explicit trusted binary still wins.
                exe.unlink()
                with patch.object(sdk, "Popen", side_effect=FileNotFoundError) as spawn:
                    with self.assertRaises(sdk.DashDOMError):
                        sdk.DashDOM()
                    spawn.assert_not_called()
                    with self.assertRaises(FileNotFoundError):
                        sdk.DashDOM(binary=Path("trusted") / exe.name)
                    self.assertEqual(spawn.call_args.args[0], [str(Path("trusted") / exe.name), "mcp"])


if __name__ == "__main__":
    unittest.main()
