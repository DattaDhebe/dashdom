"""Install disposable single-host package fixtures offline and launch their own native workers."""
import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_npm as npm
import package_wheel as wheels


PYTHON = """
import sys
from pathlib import Path
sys.path.insert(0, str(Path('python').resolve()))
import dashdom
if Path(dashdom.__file__).resolve() != Path('python/dashdom/__init__.py').resolve():
    raise RuntimeError('wrong Python installation')
with dashdom.DashDOM(https_only=True, allow_origins=['https://example.org']) as browser:
    tools = {tool['name'] for tool in browser.tools}
    if not {'dashdom_workflow', 'dashdom_navigate', 'dashdom_close_session'} <= tools:
        raise RuntimeError('missing Python tools')
    browser.tab().close()
print('Installed Python SDK opened and closed a native MCP session.')
"""

NODE = """
import {DashDOM} from 'dashdom';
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
console.log('Installed Node SDK opened and closed a native MCP session.');
"""


def check(binary, uv):
    machine = {'x86_64': 'x64', 'amd64': 'x64', 'aarch64': 'arm64', 'arm64': 'arm64'}
    host = sys.platform + '-' + machine[platform.machine().lower()]
    npm_cli = shutil.which('npm.cmd' if os.name == 'nt' else 'npm')
    node = shutil.which('node')
    if not npm_cli or not node or host not in wheels.TAGS:
        raise RuntimeError("Expected Node, npm and a supported native distribution platform")
    # Test the forthcoming SDK layout even while Cargo.toml names an earlier stable release.
    # These single-host fixtures stay in this temporary directory for the entire run.
    with TemporaryDirectory(prefix='dashdom-sdk-') as folder:
        root = Path(folder)
        source = binary.read_bytes()
        version = '1.7.0'
        with patch.object(wheels, 'VERSION', version):
            wheel = wheels.build_wheel(root, host, source, b'fixture', b'fixture')
        with patch.object(npm, 'read_archives', return_value=[(host, source, b'fixture')]):
            tarball = npm.package(root, version)
        env = dict(os.environ, PIP_NO_INDEX='1', UV_OFFLINE='1', UV_CACHE_DIR=str(root / 'uv-cache'),
                   npm_config_cache=str(root / 'npm-cache'), npm_config_offline='true')
        pip = ([str(uv), 'pip', 'install', '--python', sys.executable] if uv else
               [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check'])
        subprocess.run([*pip, '--no-index', '--no-deps', '--target', 'python', wheel.name],
                       cwd=root, env=env, check=True, timeout=120)
        subprocess.run([npm_cli, 'install', '--offline', '--ignore-scripts', '--no-audit',
                        '--no-fund', '--no-package-lock', '--prefix', '.', './' + tarball.name],
                       cwd=root, env=env, check=True, timeout=120)
        # Neither package may fall back to a development checkout or a global CLI.
        env.update(PATH=str(root), PYTHONPATH='', NODE_PATH='')
        subprocess.run([sys.executable, '-I', '-B', '-c', PYTHON], cwd=root,
                       env=env, check=True, timeout=30)
        subprocess.run([node, '--input-type=module', '-e', NODE], cwd=root,
                       env=env, check=True, timeout=30)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('--uv', type=Path, help='Optional local uv binary for Python without pip')
    opts = parser.parse_args()
    check(opts.binary.resolve(strict=True), opts.uv.resolve(strict=True) if opts.uv else None)
