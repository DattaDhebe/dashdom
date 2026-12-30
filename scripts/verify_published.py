"""Check local DashDOM downloads against trusted reports and public GitHub attestations.

Use Python 3.11+ and an authenticated GitHub CLI. The CLI queries GitHub
for provenance only after every local file matches the release report.
"""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_release import inventory, require
from package_npm import release_version

REPO = "DattaDhebe/dashdom"


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items), "Repeated JSON field")
    return obj


def read_report(path):
    with path.open("rb") as source:
        raw = source.read(1024 * 1024 + 1)
    require(len(raw) <= 1024 * 1024, f"Oversized {path.name}")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    require(isinstance(data, dict), f"Expected an object in {path.name}")
    return data


def workflows(version):
    manifests = inventory(version)
    require(release_version(version) >= (1, 9, 0), "Expected a signed release from v1.9.0 onward")
    primary = manifests["SHA256SUMS"] | {"SHA256SUMS"}
    installers = manifests["SHA256SUMS-installers"] | {"SHA256SUMS-installers"}
    images = set()
    for manifest, names in manifests.items():
        if manifest.endswith(".sha256"):
            # Native archives are also covered by the primary manifest.
            group = primary if names <= primary else images
            group.update(names | {manifest})
    require((len(primary), len(installers), len(images)) == (15, 11, 4)
            and len(primary | installers | images) == 30, "Unexpected release inventory")
    return {"ci": primary, "installers": installers, "container": images}


def check_file(path, expected):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size > 0,
            f"Missing or invalid release file {path.name}")
    with path.open("rb") as stream:
        require(file_digest(stream, "sha256").hexdigest() == expected, f"SHA-256 mismatch for {path.name}")


def verify(results, downloads):
    packages = read_report(results / "packages.json")
    sources = read_report(results / "provenance.json")
    version = packages.get("version")
    require(isinstance(version, str) and sources.get("version") == version, "Release versions differ")
    groups = workflows(version)
    require(set(sources) == {"version", *groups} and all(
        isinstance(sources[k], str) and re.fullmatch("[0-9a-f]{40}", sources[k]) for k in groups
    ), "Expected one full commit ID for each signing workflow")
    require(packages.get("commit") == sources["ci"], "Package report and tag commit differ")
    assets = packages.get("assets")
    require(isinstance(assets, dict) and set(assets) == set.union(*groups.values()),
            "Expected exactly the 30 release assets in packages.json")
    downloads = downloads.resolve(strict=True)
    for name, digest in assets.items():
        check_file(downloads / name, digest)

    for job, names in groups.items():
        ref = f"refs/tags/v{version}" if job == "ci" else "refs/heads/main"
        for name in sorted(names):
            path = downloads / name
            # Inherit gh authentication from the caller, including Actions GH_TOKEN.
            subprocess.run([
                "gh", "attestation", "verify", str(path), "--repo", REPO,
                "--signer-workflow", f"{REPO}/.github/workflows/{job}.yml",
                "--source-ref", ref, "--source-digest", sources[job], "--deny-self-hosted-runners",
            ], stdin=subprocess.DEVNULL, check=True, timeout=60)
            check_file(path, assets[name])
    return version, len(assets)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="Trusted directory containing packages.json and provenance.json")
    parser.add_argument("downloads", type=Path, help="Directory of downloaded release files")
    args = parser.parse_args(argv)
    try:
        version, count = verify(args.results, args.downloads)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(f"Verified SHA-256 and GitHub provenance for all {count} DashDOM v{version} downloads.")


if __name__ == "__main__":
    main()
