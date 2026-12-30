"""Plan a two-release SDK upgrade using committed DashDOM package records."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from package_wheel import TAGS
from package_npm import release_version


def plan(root, platform):
    current = tomllib.loads((root / "Cargo.toml").read_text(encoding="utf-8"))["package"]["version"]
    records = {}
    for path in (root / "docs/results").glob("v*/packages.json"):
        name = path.parent.name[1:]
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", name):
            continue
        if (1, 6, 0) <= release_version(name) <= release_version(current):
            records[name] = path
    versions = sorted(records, key=release_version)[-2:]
    if len(versions) != 2 or versions[-1] != current:
        raise ValueError("Expected records for the current release and its predecessor from v1.6.0 onward")
    result = []
    for version in versions:
        path = records[version]
        record = json.loads(path.read_bytes())
        names = [f"dashdom-{version}-py3-none-{TAGS[platform]}.whl", f"dashdom-{version}.tgz"]
        if record["version"] != version or platform not in record["executables"] or any(
                name not in record["assets"] for name in names):
            raise ValueError(f"Missing or inconsistent SDK package record for {version} on {platform}")
        result.append((version, path, names))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=TAGS, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--download", type=Path)
    action.add_argument("--verify", type=Path)
    args = parser.parse_args()
    releases = plan(ROOT, args.platform)
    print(f"Checking {args.platform} from {releases[0][0]} to {releases[1][0]}", flush=True)
    if args.download:
        for version, _, names in releases:
            subprocess.run(["gh", "release", "download", f"v{version}", "--repo", "DattaDhebe/dashdom",
                            "--dir", str(args.download), "-p", names[0], "-p", names[1]],
                           check=True, timeout=180)
    else:
        subprocess.run([sys.executable, "-B", str(ROOT / "scripts/check_installed_sdk.py"),
                        "--published", str(args.verify), "--record", str(releases[1][1]),
                        "--previous-record", str(releases[0][1])], check=True)


if __name__ == "__main__":
    main()
