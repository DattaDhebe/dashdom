"""Build a self-contained MCP bundle and its public Registry metadata."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_npm import read_archives

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "https://github.com/DattaDhebe/dashdom"
DESCRIPTION = "Search long pages, fill multilingual forms and read JavaScript results in a local headless browser."

# MCPB selects the OS. Unix systems also need to select the native CPU.
LAUNCHER = b"""#!/bin/sh
set -eu
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) target=linux-x64 ;;
    Linux-aarch64) target=linux-arm64 ;;
    Darwin-x86_64) target=darwin-x64 ;;
    Darwin-arm64) target=darwin-arm64 ;;
    *) echo "Unsupported DashDOM platform" >&2; exit 1 ;;
esac
exec "$(dirname "$0")/$target/dashdom" "$@"
"""


def manifest(version):
    return {
        "manifest_version": "0.3",
        "name": "dashdom",
        "display_name": "DashDOM",
        "version": version,
        "description": DESCRIPTION,
        "author": {"name": "DattaDhebe", "url": "https://github.com/DattaDhebe"},
        "repository": {"type": "git", "url": REPOSITORY},
        "documentation": REPOSITORY + "/blob/main/docs/CLIENTS.md",
        "license": "MIT",
        "keywords": ["browser", "headless", "automation", "web", "forms"],
        "server": {
            "type": "binary",
            "entry_point": "server/dashdom",
            "mcp_config": {
                "command": "${__dirname}/server/dashdom",
                "args": ["mcp"],
                "platform_overrides": {
                    "win32": {"command": "${__dirname}/server/win32-x64/dashdom.exe", "args": ["mcp"]}
                },
            },
        },
        "compatibility": {"platforms": ["linux", "darwin", "win32"]},
        "tools_generated": True,
    }


def registry_entry(version, bundle):
    return {
        "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
        "name": "io.github.DattaDhebe/dashdom",
        "title": "DashDOM",
        "description": DESCRIPTION,
        "version": version,
        "repository": {"url": REPOSITORY, "source": "github"},
        "websiteUrl": REPOSITORY,
        "packages": [{
            "registryType": "mcpb",
            "identifier": f"{REPOSITORY}/releases/download/v{version}/{bundle.name}",
            "fileSha256": hashlib.sha256(bundle.read_bytes()).hexdigest(),
            "transport": {"type": "stdio"},
        }],
    }


def package(dist, version):
    bundle = dist / f"dashdom-{version}.mcpb"
    with zipfile.ZipFile(bundle, "w") as archive:
        def add(name, data, mode=0o644):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode) << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)

        add("manifest.json", json.dumps(manifest(version), indent=2) + "\n")
        add("LICENSE", (ROOT / "LICENSE").read_bytes())
        add("README.md", (ROOT / "docs/INSTALL.md").read_bytes())
        add("server/dashdom", LAUNCHER, 0o755)
        for platform, executable, notices in read_archives(dist, version):
            name = "dashdom.exe" if platform == "win32-x64" else "dashdom"
            add(f"server/{platform}/{name}", executable, 0o755)
            add(f"server/{platform}/THIRD-PARTY-NOTICES.txt", notices)

    metadata = json.dumps(registry_entry(version, bundle), indent=2) + "\n"
    (dist / "server.json").write_text(metadata, encoding="utf-8")
    return bundle


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("version")
    args = parser.parse_args()
    print(package(args.dist, args.version))
