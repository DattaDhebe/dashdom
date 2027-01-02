"""Install local SDK fixtures or verified release packages offline and exercise their native workers."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_npm as npm
import package_wheel as wheels
from check_agent_setup import Handler
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from fixture_http import LoopbackServer
from check_release import inventory, require


class Fixture(Handler):
    def do_GET(self):
        if self.path not in ('/python-action', '/node-action'):
            return super().do_GET()
        self.server.requests.append((self.path, self.headers.get("Cookie")))
        body = b"""<button>Count</button><output>Initial state</output><script>
            let total=0;
            document.querySelector('button').onclick = () => {
              document.querySelector('output').textContent = 'Total ' + (++total);
            };
        </script>"""
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


PYTHON = """
import os
import sys
from pathlib import Path
root = Path('python').resolve()
if os.environ.get('DASHDOM_TEST_UV'):
    sys.path.insert(0, str(root))
import dashdom
if not Path(dashdom.__file__).resolve().is_relative_to(root):
    raise RuntimeError('wrong Python installation')
with dashdom.DashDOM(https_only=True, allow_origins=['https://example.org']) as browser:
    tools = {tool['name'] for tool in browser.tools}
    if not {'dashdom_workflow', 'dashdom_navigate', 'dashdom_close_session'} <= tools:
        raise RuntimeError('missing Python tools')
    browser.tab().close()
origin = os.environ['FIXTURE_ORIGIN']
page = dashdom.read_page(origin + '/python', selector='#wrap', query='Train 57',
                         allow_private_network=True, allow_origins=[origin])
if page['title'] != 'Board' or page['matches'][0]['text'] != 'Visible' or page['match_offset'] is None:
    raise RuntimeError('unexpected Python reader result')
with dashdom.DashDOM(allow_private_network=True, allow_origins=[origin]) as browser:
    tab = browser.tab('steps')
    tab.read(origin + '/python-action')
    first = tab.text_window(limit=4)
    if first['restarted'] or first['page']['next_offset'] != 4:
        raise RuntimeError('unexpected initial Python text window')
    rev = first['page']['revision']
    after = tab.click_once('counter', 'button', 'Count', revision=rev)
    try:
        browser.tab('steps').click_once('counter', 'button', 'Count', revision=after['revision'])
    except dashdom.DashDOMError as error:
        if error.diagnostic['code'] != 'duplicate_action':
            raise
    else:
        raise RuntimeError('Python repeated a click')
    refreshed = tab.text_window(offset=4, revision=rev)
    if not refreshed['restarted'] or refreshed['page']['offset'] != 0 or 'Total 1' not in refreshed['page']['text']:
        raise RuntimeError('expected Python read to start over on changed content')
print('Installed Python SDK checked both MCP access modes.')
"""

NODE = """
import {DashDOM, DashDOMError, readPage} from 'dashdom';
import assert from 'node:assert/strict';
const browser = await DashDOM.open(undefined, {httpsOnly:true, allowOrigins:['https://example.org']});
try {
    if (!(browser instanceof DashDOM)) throw new Error('wrong SDK class');
    const tools = new Set(browser.tools.map(tool => tool.name));
    for (const name of ['dashdom_navigate', 'dashdom_workflow', 'dashdom_close_session'])
        if (!tools.has(name)) throw new Error('missing Node tool ' + name);
    await browser.tab().close();
} finally {
    await browser.close();
}
const origin = process.env.FIXTURE_ORIGIN;
const page = await readPage(origin + '/node', {format:'table'}, {
    allowPrivateNetwork:true, allowOrigins:[origin]
});
if (page.title !== 'Board' || page.columns[0] !== 'Train' || page.rows[0][0] !== '57')
    throw new Error('unexpected Node reader result');
const session = await DashDOM.open(undefined, {allowPrivateNetwork:true, allowOrigins:[origin]});
try {
    const tab = session.tab('steps');
    await tab.read(origin + '/node-action');
    const first = await tab.textWindow({limit:4});
    assert.equal(first.restarted, false);
    assert.equal(first.page.next_offset, 4);
    const revision = first.page.revision;
    const after = await tab.clickOnce('counter', 'button', 'Count', {revision});
    await assert.rejects(session.tab('steps').clickOnce('counter', 'button', 'Count', {revision:after.revision}),
        error => error instanceof DashDOMError && error.diagnostic.code === 'duplicate_action');
    const refreshed = await tab.textWindow({offset:4, revision});
    assert.equal(refreshed.restarted, true);
    assert.equal(refreshed.page.offset, 0);
    assert.ok(refreshed.page.text.includes('Total 1'));
} finally {
    await session.close();
}
console.log('Installed Node SDK checked both MCP access modes.');
"""


def fixture_versions(banner):
    """Map a local build to a test package layout, retaining its exact native version."""
    if not banner.startswith('dashdom '):
        raise ValueError('Expected the native DashDOM version')
    native = banner.removeprefix('dashdom ')
    # Some early reader prototypes predate the SDK packaging threshold.
    layout = max(npm.release_version(native), (1, 7, 0))
    return native, '.'.join(map(str, layout))


def verify_digest(path, expected):
    require(path.is_file() and not path.is_symlink(), f'Missing regular file: {path}')
    with path.open('rb') as stream:
        actual = file_digest(stream, 'sha256').hexdigest()
    require(actual == expected, f'SHA-256 mismatch for {path}')


def stage_release(folder, record, root, host, *, before=None):
    """Check the exact files passed to the installers against a trusted check_release.py report."""
    report = json.loads(record.read_bytes())
    require(isinstance(report, dict) and isinstance(report.get('version'), str),
            'Expected a check_release.py report with a stable version')
    version = report['version']
    inventory(version)  # Stable numeric version only, before constructing paths.
    if before is None:
        require(npm.release_version(version) >= (1, 7, 0), 'Bundled SDKs require DashDOM v1.7.0 or later')
    else:
        require((1, 6, 0) <= npm.release_version(version) < npm.release_version(before),
                f'Expected a previous release from v1.6.0 up to but excluding v{before}')

    def digest(group, key):
        entries = report.get(group)
        value = entries.get(key) if isinstance(entries, dict) else None
        require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value),
                f'Missing or invalid {group} digest for {key}')
        return value

    worker = digest('executables', host)
    prefix = f'dashdom-{version}'
    wheel = root / f'{prefix}-py3-none-{wheels.TAGS[host]}.whl'
    tarball = root / f'{prefix}.tgz'
    for package in (wheel, tarball):
        source = folder / package.name
        expected = digest('assets', package.name)
        require(source.is_file() and not source.is_symlink(), f'Missing regular release asset: {source}')
        shutil.copyfile(source, package)
        verify_digest(package, expected)
    return wheel, tarball, version, worker


def verify_workers(root, host, digest, version):
    binary = 'dashdom.exe' if host == 'win32-x64' else 'dashdom'
    # pip relocates .data/scripts into a venv. uv --target uses a separate
    # installation layout. Both must contain one native DashDOM executable.
    site = root / 'python'
    workers = [path for path in site.rglob(binary) if path.is_file()]
    require(len(workers) == 1, 'Expected exactly one installed Python DashDOM executable')
    node = root / 'node_modules' / 'dashdom'
    pair = ((site, workers[0]), (node, node / 'native' / host / binary))
    for base, path in pair:
        require(base.resolve().is_relative_to(root.resolve()) and path.resolve().is_relative_to(base.resolve()),
                f'Executable outside its installation: {path}')
        verify_digest(path, digest)
    # Verify both hashes before executing either package.
    for _, path in pair:
        result = subprocess.run([str(path.resolve()), '--version'], cwd=root,
                                capture_output=True, text=True, timeout=15)
        require(result.returncode == 0 and result.stdout.strip() == f'dashdom {version}',
                f'Expected dashdom {version} from {path} --version')


def install(root, env, pip, npm_cli, wheel, tarball, *, upgrade=False):
    flags = ['--upgrade'] if upgrade else []
    subprocess.run([*pip, '--no-index', '--no-deps', *flags, wheel.name],
                   cwd=root, env=env, check=True, timeout=120)
    subprocess.run([npm_cli, 'install', '--offline', '--ignore-scripts', '--no-audit',
                    '--no-fund', '--no-package-lock', '--prefix', '.', './' + tarball.name],
                   cwd=root, env=env, check=True, timeout=120)


def remove_packages(root, env, npm_cli, python, uv):
    """Check removal only inside the disposable SDK consumer."""
    site = root / 'python'
    modules = root / 'node_modules'
    shim = modules / '.bin' / ('dashdom.cmd' if os.name == 'nt' else 'dashdom')
    require(shim.is_file() and (modules / 'dashdom').is_dir(), 'Missing installed npm command')
    if uv:
        uninstall = [str(uv), 'pip', 'uninstall', '--offline', '--python', python, '--target', str(site)]
    else:
        require(Path(python).parent.parent == site and (site / 'pyvenv.cfg').is_file(),
                'Expected the disposable Python environment')
        uninstall = [python, '-I', '-m', 'pip', 'uninstall', '--yes', '--disable-pip-version-check']
    subprocess.run([*uninstall, 'dashdom'], cwd=root, env=env, check=True, timeout=60)
    subprocess.run([npm_cli, 'uninstall', '--offline', '--ignore-scripts', '--no-audit',
                    '--no-fund', '--no-package-lock', '--prefix', '.', 'dashdom'],
                   cwd=root, env=env, check=True, timeout=60)
    require(not any(site.rglob('dashdom')) and not any(site.rglob('dashdom.exe'))
            and not any(site.rglob('dashdom-*.dist-info')), 'Python package left installed files')
    require(not (modules / 'dashdom').exists() and not any((modules / '.bin').glob('dashdom*')),
            'npm package left installed files')


def native_host():
    machine = {'x86_64': 'x64', 'amd64': 'x64', 'aarch64': 'arm64', 'arm64': 'arm64'}
    return sys.platform + '-' + machine.get(platform.machine().lower(), 'unknown')


def check(binary, uv, python_frameworks=None, node_frameworks=None, *, published=None, record=None,
          previous_record=None, verify_uninstall=False):
    require((binary is not None) != (published is not None), 'Choose a binary or --published')
    require((published is None) == (record is None), 'Use --published and --record together')
    require(previous_record is None or published is not None, '--previous-record requires --published')
    host = native_host()
    npm_cli = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
    node = shutil.which('node')
    if not npm_cli or not node or host not in wheels.TAGS:
        raise RuntimeError("Expected Node, npm and a supported native distribution platform")
    # Node resolves optional dependencies from the consumer's parent.
    with TemporaryDirectory(prefix='dashdom-sdk-', dir=node_frameworks) as folder:
        root = Path(folder)
        if published is not None:
            wheel, tarball, version, worker = stage_release(published, record, root, host)
            native_version = version
            if previous_record is not None:
                old_wheel, old_tarball, old_version, old_worker = stage_release(
                    published, previous_record, root, host, before=version)
        else:
            source = binary.read_bytes()
            worker = sha256(source).hexdigest()
            banner = subprocess.check_output([binary, '--version'], text=True, timeout=15).strip()
            native_version, version = fixture_versions(banner)
            with patch.object(wheels, 'VERSION', version):
                wheel = wheels.build_wheel(root, host, source, b'fixture', b'fixture')
            with patch.object(npm, 'read_archives', return_value=[(host, source, b'fixture')]):
                tarball = npm.package(root, version)
        env = dict(os.environ, PIP_NO_INDEX='1', UV_OFFLINE='1', UV_CACHE_DIR=str(root / 'uv-cache'),
                   npm_config_cache=str(root / 'npm-cache'), npm_config_offline='true')
        if uv:
            python = sys.executable
            env['DASHDOM_TEST_UV'] = '1'
            pip = [str(uv), 'pip', 'install', '--python', python, '--target', 'python']
        else:
            # Exercise an ordinary installation. pip --target may relocate
            # scripts without rewriting the wheel's installed RECORD paths.
            env.pop('DASHDOM_TEST_UV', None)
            subprocess.run([sys.executable, '-I', '-m', 'venv', 'python'],
                           cwd=root, env=env, check=True, timeout=120)
            python = str(root / 'python' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python'))
            pip = [python, '-I', '-m', 'pip', 'install', '--disable-pip-version-check']
        if previous_record is not None:
            install(root, env, pip, npm_cli, old_wheel, old_tarball)
            verify_workers(root, host, old_worker, old_version)
            print(f'Checked v{old_version} on {host} before upgrade with native SHA-256 {old_worker}.', flush=True)
        install(root, env, pip, npm_cli, wheel, tarball, upgrade=previous_record is not None)
        verify_workers(root, host, worker, native_version)
        installer_env = env.copy()
        if verify_uninstall:
            # Exercise the npm-generated command shim separately from native worker checks.
            result = subprocess.run([npm_cli, 'exec', '--offline', '--ignore-scripts', '--prefix', '.',
                                     '--', 'dashdom', '--version'], cwd=root, env=installer_env,
                                    capture_output=True, text=True, check=True, timeout=30)
            require(result.stdout.strip() == f'dashdom {native_version}', 'Unexpected npm command version')
        # Neither package may fall back to a development checkout or a global CLI.
        env.update(PATH=str(root), PYTHONPATH='', NODE_PATH='')
        with LoopbackServer(Fixture) as server:
            server.requests = []
            env['FIXTURE_ORIGIN'] = f'http://127.0.0.1:{server.server_port}'
            thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                subprocess.run([python, '-I', '-B', '-c', PYTHON], cwd=root,
                               env=env, check=True, timeout=30)
                subprocess.run([node, '--input-type=module', '-e', NODE], cwd=root,
                               env=env, check=True, timeout=30)
            finally:
                server.shutdown()
                thread.join(timeout=5)
            if server.requests != [('/python', None), ('/python-action', None),
                                   ('/node', None), ('/node-action', None)]:
                raise RuntimeError('Unexpected requests from installed SDK fixtures')
        adapters = Path(__file__).resolve().parents[1] / 'integrations' / 'frameworks'
        if node_frameworks:
            for name in ('langchain.mjs', 'test_langchain.mjs'):
                shutil.copyfile(adapters / name, root / name)
            subprocess.run([node, 'test_langchain.mjs'], cwd=root, env=env, check=True, timeout=60)
        if python_frameworks:
            subprocess.run([python, '-I', '-B', str(adapters / 'test_adapters.py'),
                            '--installed', str(root / 'python'), '--libs', str(python_frameworks)],
                           cwd=root, env=env, check=True, timeout=750)
        if verify_uninstall:
            remove_packages(root, installer_env, npm_cli, python, uv)
        if published is not None:
            print(f'Checked v{version} on {host} against {record} with native SHA-256 {worker}.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('binary', type=Path, nargs='?', help='Build temporary fixtures from this native executable')
    mode.add_argument('--published', type=Path, help='Local release directory with the host wheel and npm .tgz')
    parser.add_argument('--record', type=Path, help='Trusted local packages.json produced by check_release.py')
    parser.add_argument('--previous-record', type=Path,
                        help='Also test upgrading in place from this earlier release in --published (v1.6.0+)')
    parser.add_argument('--uv', type=Path, help='Optional local uv binary for Python without pip')
    parser.add_argument('--python-frameworks', type=Path, help='Trusted optional framework site-packages directory')
    parser.add_argument('--node-frameworks', type=Path, help='Trusted consumer directory containing node_modules')
    opts = parser.parse_args()
    try:
        check(*(path.resolve(strict=True) if path else None
                for path in (opts.binary, opts.uv, opts.python_frameworks, opts.node_frameworks)),
              published=opts.published, record=opts.record, previous_record=opts.previous_record)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
