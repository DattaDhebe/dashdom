"""Exercise release selection and verification without running an installer or worker."""
from hashlib import sha256
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_installed_sdk as sdk


class TestInstalledSDK(unittest.TestCase):
    def test_fixture_layout_does_not_change_the_expected_executable_version(self):
        for native, layout in [('1.6.0', '1.7.0'), ('1.8.0', '1.8.0'), ('2.0.0-rc.1', '2.0.0')]:
            self.assertEqual(sdk.fixture_versions(f'dashdom {native}'), (native, layout))
        for banner in ['other 1.8.0', 'dashdom ../1.8.0', 'dashdom 1.8.0 extra']:
            with self.assertRaises(ValueError):
                sdk.fixture_versions(banner)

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

    def previous(self, version='1.6.0'):
        old = self.folder / 'previous.json'
        report = dict(version=version, assets={}, executables={'win32-x64': sha256(b'old').hexdigest()})
        for suffix in ('-py3-none-win_amd64.whl', '.tgz'):
            path = self.folder / f'dashdom-{version}{suffix}'
            path.write_bytes(path.name.encode())
            report['assets'][path.name] = sha256(path.read_bytes()).hexdigest()
        old.write_text(json.dumps(report), encoding='utf-8')
        return old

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
        with self.assertRaisesRegex(ValueError, '--previous-record requires --published'):
            sdk.check(self.wheel, None, previous_record=self.record)

    def test_previous_version_is_stable_and_strictly_earlier(self):
        for version in ('1.5.9', '1.6.0-rc.1', '1.8.1', '1.10.0'):
            with self.subTest(version=version), self.assertRaises(ValueError):
                sdk.stage_release(self.folder, self.previous(version), self.root, 'win32-x64', before='1.8.1')
        old = sdk.stage_release(self.folder, self.previous('1.9.2'), self.root, 'win32-x64', before='1.10.0')
        self.assertEqual(old[2], '1.9.2')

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

    def test_upgrade_verifies_previous_pair_before_starting_installers(self):
        self.record.write_text(json.dumps(self.report), encoding='utf-8')
        old = self.previous()
        (self.folder / 'dashdom-1.6.0.tgz').write_bytes(b'wrong')
        with (patch.object(sdk.sys, 'platform', 'win32'), patch.object(sdk.platform, 'machine', return_value='AMD64'),
              patch.object(sdk.shutil, 'which', return_value='installed'),
              patch.object(sdk.subprocess, 'run') as run, self.assertRaisesRegex(ValueError, 'SHA-256')):
            sdk.check(None, None, published=self.folder, record=self.record, previous_record=old)
        run.assert_not_called()

    def test_in_place_upgrade_rejects_stale_node_version_before_sdk_use(self):
        self.record.write_text(json.dumps(self.report), encoding='utf-8')
        old = self.previous()
        installed = []
        probed = []

        def run(cmd, *, cwd, **kwargs):
            if cmd[-1] == '--version':
                path = Path(cmd[0])
                probed.append(path)
                version = '1.6.0' if len(probed) != 3 else '1.8.1'
                return CompletedProcess(cmd, 0, f'dashdom {version}\n')
            is_python = cmd[0] == 'uv'
            previous = '1.6.0' in cmd[-1]
            if is_python:
                self.assertEqual('--upgrade' in cmd, not previous)
                self.assertIn('--no-index', cmd)
                path = cwd / 'python/bin/dashdom.exe'
            else:
                self.assertIn('--offline', cmd)
                self.assertIn('--ignore-scripts', cmd)
                path = cwd / 'node_modules/dashdom/native/win32-x64/dashdom.exe'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'old' if previous else b'native')
            installed.append(path.resolve())

        with (patch.object(sdk.sys, 'platform', 'win32'), patch.object(sdk.platform, 'machine', return_value='AMD64'),
              patch.object(sdk.shutil, 'which', return_value='npm'), patch.object(sdk.subprocess, 'run', run),
              patch('builtins.print'),
              patch.object(sdk, 'LoopbackServer') as server, self.assertRaisesRegex(ValueError, 'dashdom 1.8.1')):
            sdk.check(None, Path('uv'), published=self.folder, record=self.record, previous_record=old)
        server.assert_not_called()
        self.assertEqual(len(probed), 4)
        self.assertEqual(probed, installed)
        self.assertEqual(probed[:2], probed[2:])

    def test_failed_previous_probe_stops_before_upgrade(self):
        self.record.write_text(json.dumps(self.report), encoding='utf-8')
        previous = self.previous()

        def install(root, *args, **kwargs):
            for path in (root / 'python/bin/dashdom.exe', root / 'node_modules/dashdom/native/win32-x64/dashdom.exe'):
                path.parent.mkdir(parents=True)
                path.write_bytes(b'old')

        with (patch.object(sdk.sys, 'platform', 'win32'), patch.object(sdk.platform, 'machine', return_value='AMD64'),
              patch.object(sdk.shutil, 'which', return_value='npm'), patch.object(sdk, 'install', wraps=install) as run,
              patch.object(sdk.subprocess, 'run', return_value=CompletedProcess([], 1, 'dashdom 1.6.0\n')),
              self.assertRaisesRegex(ValueError, 'dashdom 1.6.0')):
            sdk.check(None, Path('uv'), published=self.folder, record=self.record, previous_record=previous)
        run.assert_called_once()

    @patch.object(sdk.subprocess, 'run')
    def test_installed_executables_match_on_all_packaged_hosts(self, run):
        run.return_value = CompletedProcess([], 0, 'dashdom 1.8.1\n')
        for host in sdk.wheels.TAGS:
            binary, scripts = ('dashdom.exe', 'Scripts') if host == 'win32-x64' else ('dashdom', 'bin')
            root = self.root / host
            python = root / 'python' / scripts / binary
            node = root / 'node_modules/dashdom/native' / host / binary
            for path in (python, node):
                path.parent.mkdir(parents=True)
                path.write_bytes(b'native')
            sdk.verify_workers(root, host, self.worker, '1.8.1')
            self.assertEqual([call.args[0] for call in run.call_args_list],
                             [[str(p.resolve()), '--version'] for p in (python, node)])
            run.reset_mock()
            for path in (python, node):
                with self.subTest(path=path):
                    path.write_bytes(b'changed')
                    with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
                        sdk.verify_workers(root, host, self.worker, '1.8.1')
                    path.unlink()
                    with self.assertRaises(ValueError):
                        sdk.verify_workers(root, host, self.worker, '1.8.1')
                    path.write_bytes(b'native')
            (root / 'python' / binary).write_bytes(b'native')
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                sdk.verify_workers(root, host, self.worker, '1.8.1')
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
