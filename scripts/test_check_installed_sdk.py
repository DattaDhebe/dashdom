"""Exercise release selection and verification without running an installer or worker."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_installed_sdk as sdk


class TestInstalledSDK(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder / 'staging'
        self.root.mkdir()
        self.record = self.folder / 'packages.json'
        self.wheel = self.folder / 'dashdom-1.8.1-py3-none-win_amd64.whl'
        self.tarball = self.folder / 'dashdom-1.8.1.tgz'
        self.worker = sha256(b'native').hexdigest()
        self.report = dict(version='1.8.1', assets={}, executables={'win32-x64': self.worker})
        for path in (self.wheel, self.tarball):
            path.write_bytes(path.name.encode())
            self.report['assets'][path.name] = sha256(path.read_bytes()).hexdigest()

    def stage(self, host='win32-x64'):
        self.record.write_text(json.dumps(self.report), encoding='utf-8')
        return sdk.stage_release(self.folder, self.record, self.root, host)

    def test_staged_bytes_are_independent_and_match_the_record(self):
        wheel, tarball, version, digest = self.stage()
        self.assertEqual((version, digest), ('1.8.1', self.worker))
        for original, staged in ((self.wheel, wheel), (self.tarball, tarball)):
            self.assertEqual(staged, self.root / original.name)
            original.write_bytes(b'changed')
            self.assertEqual(staged.read_bytes(), original.name.encode())

    def test_rejects_missing_or_changed_assets_before_install(self):
        for asset in (self.wheel, self.tarball):
            with self.subTest(asset=asset.name):
                asset.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
                    self.stage()
                asset.unlink()
                with self.assertRaisesRegex(ValueError, 'Missing regular release asset'):
                    self.stage()
                asset.write_bytes(asset.name.encode())

    def test_release_and_host_must_have_supported_digests(self):
        with self.assertRaisesRegex(ValueError, 'executables digest for linux-arm64'):
            self.stage('linux-arm64')
        self.report['assets'][self.tarball.name] = 'not a digest'
        with self.assertRaisesRegex(ValueError, 'assets digest'):
            self.stage()
        for version in ('1.6.9', '1.7.0-rc.1', '../1.8.1', None):
            self.report['version'] = version
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.stage()

    def test_rejects_mixed_modes_or_missing_record(self):
        for binary, folder, record in [(None, self.folder, None), (self.wheel, None, self.record),
                                       (self.wheel, self.folder, self.record), (None, None, None)]:
            with self.subTest(binary=binary, folder=folder, record=record), self.assertRaises(ValueError):
                sdk.check(binary, None, published=folder, record=record)

    def test_tampered_download_never_reaches_installers_or_fixture_packagers(self):
        self.record.write_text(json.dumps(self.report), encoding='utf-8')
        self.wheel.write_bytes(b'tampered')
        with (patch.object(sdk.sys, 'platform', 'win32'), patch.object(sdk.platform, 'machine', return_value='AMD64'),
              patch.object(sdk.shutil, 'which', return_value='installed'),
              patch.object(sdk.subprocess, 'run') as run, patch.object(sdk.wheels, 'build_wheel') as build,
              patch.object(sdk.npm, 'package') as package, self.assertRaisesRegex(ValueError, 'SHA-256')):
            sdk.check(None, None, published=self.folder, record=self.record)
        for operation in (run, build, package):
            operation.assert_not_called()

    def test_installed_executables_match_on_both_layouts(self):
        for host, binary, scripts in [('win32-x64', 'dashdom.exe', 'Scripts'), ('linux-x64', 'dashdom', 'bin')]:
            root = self.root / host
            python = root / 'python' / scripts / binary
            node = root / 'node_modules/dashdom/native' / host / binary
            for path in (python, node):
                path.parent.mkdir(parents=True)
                path.write_bytes(b'native')
            sdk.verify_workers(root, host, self.worker)
            for path in (python, node):
                with self.subTest(path=path):
                    path.write_bytes(b'changed')
                    with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
                        sdk.verify_workers(root, host, self.worker)
                    path.unlink()
                    with self.assertRaises(ValueError):
                        sdk.verify_workers(root, host, self.worker)
                    path.write_bytes(b'native')
            (root / 'python' / binary).write_bytes(b'native')
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                sdk.verify_workers(root, host, self.worker)


if __name__ == '__main__':
    unittest.main()
