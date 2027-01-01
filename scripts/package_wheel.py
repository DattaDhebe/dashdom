"""Package a verified native CLI and, starting with v1.7, its Python client."""

import argparse
from base64 import urlsafe_b64encode
from hashlib import sha256
from pathlib import Path
import sys
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_npm import NOTICES, TARGETS, read_archives

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2.1.1"
MANIFEST_SHA256 = "9e853262a9811639cdf14c42b150cd721a9edcab2d90fe1e9e4f8edc19445954"
# Linux's highest required glibc symbol and macOS deployment targets in the release.
TAGS = {
    "linux-x64": "manylinux_2_35_x86_64",
    "linux-arm64": "manylinux_2_35_aarch64",
    "darwin-x64": "macosx_10_12_x86_64",
    "darwin-arm64": "macosx_11_0_arm64",
    "win32-x64": "win_amd64",
}


def verify_release(source):
    manifest = (source / "SHA256SUMS").read_bytes()
    if sha256(manifest).hexdigest() != MANIFEST_SHA256:
        raise ValueError(f"Unexpected v{VERSION} checksum manifest")
    digests = {name: digest for digest, name in
               (row.split() for row in manifest.decode("ascii").splitlines())}
    for target in TARGETS.values():
        ext = "zip" if "windows" in target else "tar.gz"
        name = f"dashdom-{VERSION}-{target}.{ext}"
        if sha256((source / name).read_bytes()).hexdigest() != digests[name]:
            raise ValueError(f"Release archive changed: {name}")


def build_wheel(output, platform, binary, notices, license_text):
    name = f"dashdom-{VERSION}"
    info = f"{name}.dist-info"
    tag = f"py3-none-{TAGS[platform]}"
    executable = "dashdom.exe" if platform == "win32-x64" else "dashdom"
    path = output / f"{name}-{tag}.whl"
    # Earlier release assets were CLI-only. Preserve their archive layout
    # and metadata when replaying an older pinned installer workflow.
    version = tuple(map(int, VERSION.split(".")))
    sdk = version >= (1, 7, 0)
    summary = "Standalone headless browser with a local MCP server and JSON CLI"
    description_header = ""
    if version > (2, 1, 1):
        with (ROOT / "pyproject.toml").open("rb") as project:
            summary = tomllib.load(project)["project"]["description"]
        if not isinstance(summary, str) or not summary.strip() or not summary.isprintable():
            raise ValueError("Expected a single-line project description")
        description_header = "Description-Content-Type: text/plain\n"
    usage = "Run dashdom --help for CLI usage or dashdom mcp for local stdio.\n"
    if sdk:
        client = (ROOT / "integrations/clients/dashdom.py").read_text(encoding="utf-8").encode()
        usage += "On Python 3.11 or newer, use 'from dashdom import DashDOM' for the bundled client.\n"
    records = []
    with ZipFile(path, "x") as wheel:
        def add(filename, blob, mode=0o644):
            entry = ZipInfo(filename)
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode) << 16
            wheel.writestr(entry, blob, compress_type=ZIP_DEFLATED)
            digest = urlsafe_b64encode(sha256(blob).digest()).rstrip(b"=").decode("ascii")
            records.append(f"{filename},sha256={digest},{len(blob)}\n")

        add(f"{name}.data/scripts/{executable}", binary, 0o755)
        if sdk:
            add("dashdom/__init__.py", client)
        add(f"{info}/licenses/LICENSE", license_text)
        add(f"{info}/licenses/{NOTICES}", notices)
        add(f"{info}/METADATA", (
            f"Metadata-Version: 2.4\nName: dashdom\nVersion: {VERSION}\n"
            f"Summary: {summary}\n"
            f"{description_header}"
            "License-Expression: MIT\nLicense-File: LICENSE\n"
            f"License-File: {NOTICES}\n"
            "Project-URL: Repository, https://github.com/DattaDhebe/dashdom\n\n"
            f"{usage}"
        ).encode())
        add(f"{info}/WHEEL", (
            "Wheel-Version: 1.0\nGenerator: DashDOM\nRoot-Is-Purelib: false\n"
            f"Tag: {tag}\n"
        ).encode())
        add(f"{info}/RECORD", ("".join(records) + f"{info}/RECORD,,\n").encode())
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="directory with the five archives and SHA256SUMS")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("platform", nargs="?", choices=TAGS)
    mode.add_argument("--verify-only", action="store_true",
                      help="check all release hashes and archive contents without writing a wheel")
    parser.add_argument("--output", type=Path, default=Path("dist"))
    parser.add_argument("--staging", type=Path, default=Path("staging"))
    args = parser.parse_args()
    verify_release(args.source)
    if args.verify_only:
        for platform, _, _ in read_archives(args.source, VERSION):
            print(f"Verified DashDOM {VERSION} for {platform}")
        return
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8").encode()
    for platform, binary, notices in read_archives(args.source, VERSION):
        if platform == args.platform:
            args.output.mkdir(parents=True, exist_ok=True)
            args.staging.mkdir(parents=True, exist_ok=False)
            exe = args.staging / ("dashdom.exe" if platform == "win32-x64" else "dashdom")
            exe.write_bytes(binary)
            exe.chmod(0o755)
            (args.staging / NOTICES).write_bytes(notices)
            (args.staging / "LICENSE").write_bytes(license_text)
            print(build_wheel(args.output, platform, binary, notices, license_text))
            return
    raise ValueError("Missing release build")


if __name__ == "__main__":
    main()
