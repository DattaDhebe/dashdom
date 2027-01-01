"""Install the pinned native release and check a trusted local page. Python 3.11+."""
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from threading import Thread
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from fixture_http import LoopbackServer

VERSION = "2.1.1"
RELEASE = f"https://github.com/DattaDhebe/dashdom/releases/download/v{VERSION}"
PINS = json.loads((ROOT / f"docs/results/v{VERSION}/packages.json").read_bytes())
TARGETS = {
    "win32-x64": "x86_64-pc-windows-msvc.zip",
    "linux-x64": "x86_64-unknown-linux-gnu.tar.gz",
    "linux-arm64": "aarch64-unknown-linux-gnu.tar.gz",
    "darwin-x64": "x86_64-apple-darwin.tar.gz",
    "darwin-arm64": "aarch64-apple-darwin.tar.gz",
}
MAX_ARCHIVE = 16 * 1024 * 1024


class Failure(Exception):
    """Only static messages from this class may reach the runner log."""


def require(ok, message):
    if not ok:
        raise Failure(message)


def host():
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}
    target = f"{sys.platform}-{arch.get(platform.machine().lower())}"
    require(target in TARGETS, "No native v2.1.1 archive for this runner architecture.")
    return target


def archive_name(target):
    return f"dashdom-{VERSION}-{TARGETS[target]}"


def download(name, downloads):
    if downloads:
        with (downloads / name).open("rb") as source:
            return source.read(MAX_ARCHIVE + 1)
    try:
        with urllib.request.urlopen(f"{RELEASE}/{name}", timeout=30) as source:
            require(source.status == 200, "Release download failed.")
            return source.read(MAX_ARCHIVE + 1)
    except OSError:
        raise Failure("Release download failed. Check HTTPS access to GitHub Releases.") from None


def install(folder, target, downloads=None, checksum=""):
    name = archive_name(target)
    pinned = PINS["assets"][name]
    require(PINS["version"] == VERSION and (not checksum or checksum.lower() == pinned),
            "Archive checksum mismatch. Check the target against the pinned SHA-256.")
    data = download(name, downloads)
    require(len(data) <= MAX_ARCHIVE and hashlib.sha256(data).hexdigest() == pinned,
            "Archive checksum mismatch. Refusing to unpack the download.")
    # Extract just the known regular file by name. Never honor archive paths.
    executable = "dashdom.exe" if name.endswith(".zip") else "dashdom"
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            content = package.read(executable)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as package:
            member = package.getmember(executable)
            require(member.isfile(), "Missing regular executable in release archive.")
            content = package.extractfile(member).read()
    require(hashlib.sha256(content).hexdigest() == PINS["executables"][target],
            "Executable checksum mismatch. Refusing to run it.")
    binary = folder / executable
    with binary.open("xb") as out:
        out.write(content)
    binary.chmod(0o700)
    return binary


def run(binary, *args, timeout=10, cwd=None):
    # No shell, inherited credentials, page output or raw subprocess errors in logs.
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR")
           if k in os.environ}
    try:
        process = subprocess.run([binary, *args], stdin=subprocess.DEVNULL, capture_output=True,
                                 env=env, cwd=cwd or binary.parent, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Failure("DashDOM timed out. Check the fixture and timeout-seconds.") from None
    require(process.returncode == 0, "DashDOM failed. Check the native runtime, HTML and CSS selector.")
    return process.stdout


def version(binary):
    require(run(binary, "--version").strip() == f"dashdom {VERSION}".encode(),
            "Unexpected native version.")


@contextmanager
def fixture(body):
    class Page(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path != "/" or self.headers.get("Host") != address:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with LoopbackServer(Page) as server:
        address = f"127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://{address}"
        finally:
            server.shutdown()
            thread.join(timeout=3)


def local_flags(origin):
    return ["--allow-private-network", "--allow-origin", origin]


def extract(binary, origin, selector, timeout, *, static=False):
    flags = ["--no-js"] if static else []
    data = json.loads(run(binary, *local_flags(origin), "navigate", origin + "/",
                          *flags, "--extract=" + selector, timeout=timeout))
    rows = data["elements"]
    require(rows, "Selector not found. Check the CSS selector and page script.")
    require(len(rows) == 1, "Selector matched multiple elements. Choose a unique selector.")
    return rows[0]["text"]


def inputs(env):
    file, selector, expected, seconds, digest = (
        env["DASHDOM_" + key] for key in ("FILE", "SELECTOR", "EXPECTED", "SECONDS", "SHA256"))
    for value, length in ((file, 240), (selector, 256), (expected, 512)):
        require(0 < len(value) <= length and value.isprintable(),
                "Provide short, nonempty, printable file, selector and expected inputs.")
    require(re.fullmatch(r"[1-9]|[12][0-9]|30", seconds), "timeout-seconds must be 1 through 30.")
    require(not digest or re.fullmatch("[0-9a-fA-F]{64}", digest), "Invalid archive SHA-256 format.")
    root = Path(env["GITHUB_WORKSPACE"]).resolve(strict=True)
    require(re.fullmatch(r"[a-zA-Z0-9_. /-]+\.html?", file) and not file.startswith("/")
            and ".." not in file.split("/"), "Use a workspace-relative .html file.")
    path = (root / file).resolve()
    require(path.is_relative_to(root) and path.is_file(), "Missing HTML fixture inside workspace.")
    with path.open("rb") as source:
        body = source.read(256 * 1024 + 1)
    require(0 < len(body) <= 256 * 1024, "HTML fixture must be 1 byte to 256 KiB.")
    return body, selector, expected, int(seconds), digest


def action(env, downloads=None):
    body, selector, expected, seconds, digest = inputs(env)
    folder = Path(tempfile.mkdtemp(prefix="dashdom-", dir=env["RUNNER_TEMP"])).resolve()
    try:
        binary = install(folder, host(), downloads, digest)
        version(binary)
        with fixture(body) as origin:
            actual = extract(binary, origin, selector, seconds)
        require(actual == expected, "Extracted text did not match expected. Check the local fixture.")
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"version={VERSION}\nmatches=1\n")
        with open(env["GITHUB_PATH"], "a", encoding="utf-8") as path:
            path.write(f"{folder}\n")
    except Exception:
        shutil.rmtree(folder)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--downloads", type=Path, help="Offline verification only. Pins still apply.")
    args = parser.parse_args()
    try:
        action(os.environ, args.downloads)
    except Failure as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("Installation check failed. Check the runner paths and native release archive.")
    print(f"Verified DashDOM {VERSION}. One matching element passed the text assertion.")
