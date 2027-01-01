"""Bundle verified native DashDOM archives into a standalone npm release asset."""

import argparse
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import stat
import tarfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "linux-x64": "x86_64-unknown-linux-gnu",
    "linux-arm64": "aarch64-unknown-linux-gnu",
    "darwin-x64": "x86_64-apple-darwin",
    "darwin-arm64": "aarch64-apple-darwin",
    "win32-x64": "x86_64-pc-windows-msvc",
}
NOTICES = "THIRD-PARTY-NOTICES.txt"
LAUNCHER = b"""#!/usr/bin/env node
const {spawn} = require('node:child_process');
const {join} = require('node:path');
const platform = process.platform + '-' + process.arch;
if (!PLATFORMS.includes(platform)) {
  console.error('DashDOM does not support ' + platform);
  process.exit(1);
}
const executable = process.platform === 'win32' ? 'dashdom.exe' : 'dashdom';
const binary = join(__dirname, '..', 'native', platform, executable);
const child = spawn(binary, process.argv.slice(2), {stdio: 'inherit', windowsHide: true});
const interrupt = () => child.kill('SIGINT');
const terminate = () => child.kill('SIGTERM');
process.once('SIGINT', interrupt);
process.once('SIGTERM', terminate);
child.once('error', error => {
  console.error('Cannot start DashDOM: ' + error.message);
  process.exitCode = 1;
});
child.once('exit', (code, signal) => {
  process.off('SIGINT', interrupt);
  process.off('SIGTERM', terminate);
  if (signal) process.kill(process.pid, signal);
  else process.exitCode = code;
});
""".replace(b"PLATFORMS", json.dumps(list(TARGETS)).encode())

SDK_ENTRY = b"""import {fileURLToPath} from "node:url";
import {DashDOM as Client, readPage as read} from "./dashdom.mjs";
export {DashDOMError} from "./dashdom.mjs";

function bundledBinary() {
  const platform = process.platform + "-" + process.arch;
  if (!PLATFORMS.includes(platform)) throw new Error("DashDOM does not support " + platform);
  const exe = process.platform === "win32" ? "dashdom.exe" : "dashdom";
  return fileURLToPath(new URL("./native/" + platform + "/" + exe, import.meta.url));
}

export class DashDOM extends Client {
  static async open(binary = bundledBinary(), options) {
    return super.open(binary, options);
  }
}

export async function readPage(url, fields = {}, options = {}) {
  if (!options || typeof options !== "object" || Array.isArray(options))
    throw new TypeError("Expected reader launch options");
  const {binary = bundledBinary(), ...policy} = options;
  return read(url, fields, {binary, ...policy});
}
""".replace(b"PLATFORMS", json.dumps(list(TARGETS)).encode())


def release_version(version: str):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", version):
        raise ValueError("Expected a release version such as 0.1.0")
    return tuple(map(int, version.split("-", 1)[0].split(".")))


def read_archives(dist: Path, version: str):
    """Yield (npm platform, executable, notices) without extracting any paths."""
    release_version(version)
    for platform, target in TARGETS.items():
        windows = platform == "win32-x64"
        binary = "dashdom.exe" if windows else "dashdom"
        ext = "zip" if windows else "tar.gz"
        path = dist / f"dashdom-{version}-{target}.{ext}"
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular file at {path}")
        checksum = path.with_name(path.name + ".sha256")
        if checksum.exists():
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if checksum.read_text(encoding="ascii").split() != [digest, path.name]:
                raise ValueError(f"Checksum mismatch for {path.name}")

        expected = {binary, NOTICES, "LICENSE", "README.md"}
        files = {}
        with zipfile.ZipFile(path) if windows else tarfile.open(path, "r:gz") as archive:
            for member in archive.infolist() if windows else archive:
                if windows:
                    name, size = member.orig_filename, member.file_size
                    regular = stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG)
                else:
                    name, size = member.name, member.size
                    regular = member.isfile() and not member.issparse()
                limit = 128 << 20 if name == binary else 16 << 20
                if not regular or name not in expected or not 0 < size <= limit:
                    raise ValueError(f"Invalid or duplicate member {name!r} in {path.name}")
                expected.remove(name)
                if name in (binary, NOTICES):
                    with archive.open(member) if windows else archive.extractfile(member) as source:
                        files[name] = source.read()
            if expected:
                raise ValueError(f"Missing {sorted(expected)} in {path.name}")
        yield platform, files[binary], files[NOTICES]


def package(dist: Path, version: str) -> Path:
    release = release_version(version)
    include_sdk = release >= (1, 7, 0)
    # Keep the package.json bytes from the tagged releases when replaying an archive.
    if release < (0, 7, 0):
        description = "Standalone headless browser with a JSON CLI and local MCP server"
    elif release <= (2, 1, 1):
        description = ("A fast, lightweight browser engine for automation, crawling and AI agents. "
                       "JavaScript execution, no graphical rendering.")
    else:
        description = ("Run DashDOM locally from Node to extract a scripted page as JSON or Markdown, "
                       "or start the browser over stdio MCP.")
    metadata = {
        "name": "dashdom",
        "version": version,
        "description": description,
        "mcpName": "io.github.DattaDhebe/dashdom",
        "license": "MIT",
        "repository": "github:DattaDhebe/dashdom",
        "bin": {"dashdom": "bin/dashdom.cjs"},
    }
    if include_sdk:
        metadata["types"] = "./dashdom.d.mts"
        metadata["exports"] = {".": {"types": "./dashdom.d.mts", "import": "./index.mjs"}}
    output = BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=0, compresslevel=6) as gz, \
            tarfile.open(fileobj=gz, mode="w") as tar:
        def add(name, data, mode=0o644):
            entry = tarfile.TarInfo("package/" + name)
            entry.mode = mode
            entry.size = len(data)
            tar.addfile(entry, BytesIO(data))

        add("package.json", json.dumps(metadata, indent=2).encode() + b"\n")
        add("bin/dashdom.cjs", LAUNCHER, 0o755)
        if include_sdk:
            add("index.mjs", SDK_ENTRY)
            for name in ("dashdom.mjs", "dashdom.d.mts"):
                add(name, (ROOT / "integrations" / "clients" / name).read_text(encoding="utf-8").encode())
        add("LICENSE", (ROOT / "LICENSE").read_text(encoding="utf-8").encode())
        add("README.md", b"# DashDOM\n\nRun dashdom --help for CLI usage or dashdom mcp for stdio.\n"
            b"Includes native builds for Linux (glibc) and macOS on x64/arm64 and Windows x64.\n")
        for platform, executable, notices in read_archives(dist, version):
            binary = "dashdom.exe" if platform == "win32-x64" else "dashdom"
            add(f"native/{platform}/{binary}", executable, 0o755)
            add(f"native/{platform}/{NOTICES}", notices)
    path = dist / f"dashdom-{version}.tgz"
    if path.is_symlink():
        raise ValueError(f"Refusing to write through symlink {path}")
    path.write_bytes(output.getbuffer())
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("version")
    args = parser.parse_args()
    print(package(args.dist, args.version))
