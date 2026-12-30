"""Verify a local copy of a stable GitHub release and its hosted measurements offline."""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_npm import NOTICES, SDK_ENTRY, TARGETS, read_archives, release_version
from package_wheel import TAGS
import render_hosted
import source_sbom

REPO = "https://github.com/DattaDhebe/dashdom"
TARGETS_BELOW = dict(startup_median_ms=20, idle_resident_median_bytes=20_000_000, executable_bytes=15_000_000)


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def inventory(version):
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "Expected a stable numeric version")
    prefix = f"dashdom-{version}"
    native = {f"{prefix}-{t}." + ("zip" if p == "win32-x64" else "tar.gz") for p, t in TARGETS.items()}
    primary = native | {prefix + ".mcpb", prefix + ".tgz", "server.json"}
    if release_version(version) >= (1, 9, 0):
        primary.add(prefix + ".cdx.json")
    wheels = {f"{prefix}-py3-none-{tag}.whl" for tag in TAGS.values()}
    installers = wheels | {f"{prefix}-winget.zip", f"{prefix}-1.aarch64.rpm", f"{prefix}-1.x86_64.rpm",
                           f"dashdom_{version}-1_amd64.deb", f"dashdom_{version}-1_arm64.deb"}
    images = {f"{prefix}-docker-linux-{arch}.tar.gz" for arch in ("amd64", "arm64")}
    return {"SHA256SUMS": primary, "SHA256SUMS-installers": installers,
            **{name + ".sha256": {name} for name in native | images}}


def check_manifest(text, expected, digests):
    remaining = expected.copy()
    for row in text.splitlines():
        digest, name = row.split()
        name = name.removeprefix("./")
        require(name in remaining and digests[name] == digest, f"Invalid checksum entry for {name}")
        remaining.remove(name)
    require(not remaining, f"Missing checksum entries for {sorted(remaining)}")


def check_assets(version, metadata, folder):
    manifests = inventory(version)
    tag = "v" + version
    require(metadata["tag_name"] == tag and metadata["draft"] is False and metadata["prerelease"] is False
            and metadata["html_url"] == f"{REPO}/releases/tag/{tag}", "Wrong release, draft or prerelease")
    remaining = set(manifests).union(*manifests.values())
    hashes = {}
    for asset in metadata["assets"]:
        name = asset["name"]
        require(name in remaining, f"Unexpected or repeated asset {name}")
        remaining.remove(name)
        require(asset["browser_download_url"] == f"{REPO}/releases/download/{tag}/{name}"
                and asset["state"] == "uploaded", f"Wrong release URL or state for {name}")
        path = folder / name
        require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size == asset["size"],
                f"Missing file or incorrect size for {name}")
        with path.open("rb") as stream:
            hashes[name] = file_digest(stream, "sha256").hexdigest()
        require(asset["digest"] == "sha256:" + hashes[name], f"GitHub digest mismatch for {name}")
    require(not remaining, f"Missing release assets {sorted(remaining)}")
    for name, entries in manifests.items():
        check_manifest((folder / name).read_text(encoding="ascii"), entries, hashes)
    return hashes


def read_member(archive, name, limit):
    if isinstance(archive, ZipFile):
        info = archive.getinfo(name)
        require(0 < info.file_size <= limit, f"Invalid size for {name}")
        return archive.read(info)
    info = archive.getmember(name)
    require(info.isfile() and not info.issparse() and 0 < info.size <= limit, f"Invalid member {name}")
    with archive.extractfile(info) as source:
        return source.read()


def sdk_sources(commit):
    # Read the release source even if the checkout has moved on.
    return {name: subprocess.check_output(
        ["git", "show", f"{commit}:integrations/clients/{name}"],
        cwd=render_hosted.ROOT).replace(b"\r\n", b"\n")
        for name in ("dashdom.py", "dashdom.mjs", "dashdom.d.mts")}


def check_sdk(archive, sources):
    if isinstance(archive, ZipFile):
        expected = {"dashdom/__init__.py": sources["dashdom.py"]}
    else:
        manifest = json.loads(read_member(archive, "package/package.json", 1 << 20))
        require(manifest.get("types") == "./dashdom.d.mts" and
                manifest.get("exports", {}).get(".") == {"types": "./dashdom.d.mts", "import": "./index.mjs"},
                "Invalid Node SDK entry point")
        expected = {"package/index.mjs": SDK_ENTRY, "package/dashdom.mjs": sources["dashdom.mjs"],
                    "package/dashdom.d.mts": sources["dashdom.d.mts"]}
    for name, data in expected.items():
        require(read_member(archive, name, len(data)) == data, f"SDK mismatch for {name}")


def check_source_inventory(folder, version, commit):
    if release_version(version) < (1, 9, 0):
        return
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "Expected the verified release commit")
    sources = [subprocess.check_output(["git", "show", f"{commit}:{name}"], cwd=render_hosted.ROOT,
                                       encoding="utf-8") for name in ("Cargo.toml", "Cargo.lock")]
    expected = source_sbom.generate_files(*sources)
    require(json.loads(expected)["metadata"]["component"]["version"] == version,
            "Release and tagged Cargo versions differ")
    with (folder / f"dashdom-{version}.cdx.json").open("rb") as source:
        require(source.read(len(expected) + 1) == expected, "Inventory differs from the tagged Cargo sources")


def check_measurements(hosted):
    list(render_hosted.rows(hosted))
    for row in hosted["results"]:
        measurement = row["measurement"]
        actual = {key: measurement["metrics"][key] < limit for key, limit in TARGETS_BELOW.items()}
        require(measurement["targets_strictly_below"] == TARGETS_BELOW
                and set(measurement["met"]) == set(actual)
                and all(measurement["met"][k] is v for k, v in actual.items()),
                f"Incorrect targets or results for {row['runner']}")


def verify(folder, metadata, hosted, registry):
    version = hosted["version"]
    hashes = check_assets(version, metadata, folder)
    check_measurements(hosted)
    commit = subprocess.check_output(["git", "rev-parse", "--verify", f"refs/tags/v{version}^{{commit}}"],
                                     cwd=render_hosted.ROOT, text=True).strip()
    require(hosted["commit"] == commit, "Local tag and measured source differ")
    check_source_inventory(folder, version, commit)
    executables = {r["release_target"]: r["measurement"]["executable_sha256"]
                   for r in hosted["results"] if r["release_target"]}
    sizes = {r["release_target"]: r["measurement"]["metrics"]["executable_bytes"] for r in hosted["results"]}
    require(executables.keys() == TARGETS.keys(), "Runner list differs from release platforms")
    prefix = "dashdom-" + version
    mcpb, npm = prefix + ".mcpb", prefix + ".tgz"
    for server in (registry["server"], json.loads((folder / "server.json").read_bytes())):
        require(server["version"] == version and server["name"] == "io.github.DattaDhebe/dashdom"
                and server["repository"]["url"] == REPO and server["packages"] == [{
                    "registryType": "mcpb", "identifier": f"{REPO}/releases/download/v{version}/{mcpb}",
                    "fileSha256": hashes[mcpb], "transport": {"type": "stdio"}}], "MCP record mismatch")

    with ZipFile(folder / mcpb) as bundle, tarfile.open(folder / npm, "r:gz") as node:
        sources = sdk_sources(commit) if release_version(version) >= (1, 7, 0) else None
        if sources:
            check_sdk(node, sources)
        for archive, name, names in [(bundle, "manifest.json", bundle.namelist()),
                                     (node, "package/package.json", node.getnames())]:
            require(len(names) == len(set(names)), f"Duplicate entry in {name} package")
            require(json.loads(read_member(archive, name, 1 << 20))["version"] == version,
                    f"Incorrect version in {name}")
        for platform, exe, notices in read_archives(folder, version):
            require(sha256(exe).hexdigest() == executables[platform] and len(exe) == sizes[platform],
                    f"Runner mismatch for {platform}")
            binary = "dashdom.exe" if platform == "win32-x64" else "dashdom"
            with ZipFile(folder / f"{prefix}-py3-none-{TAGS[platform]}.whl") as wheel:
                require(len(wheel.namelist()) == len(set(wheel.namelist())), "Duplicate wheel member")
                if sources:
                    check_sdk(wheel, sources)
                for file, data, path in [(binary, exe, f"{prefix}.data/scripts/{binary}"),
                                         (NOTICES, notices, f"{prefix}.dist-info/licenses/{NOTICES}")]:
                    for archive, location in [(wheel, path), (node, f"package/native/{platform}/{file}"),
                                              (bundle, f"server/{platform}/{file}")]:
                        require(read_member(archive, location, len(data)) == data, f"Mismatch for {location}")
    return dict(version=version, commit=commit, workflow=hosted["run"], executables=executables, assets=hashes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Directory containing the downloaded assets")
    parser.add_argument("release", type=Path, help="GitHub releases/tags/vVERSION API response")
    parser.add_argument("hosted", type=Path, help="Corresponding hosted.json in docs/results")
    parser.add_argument("registry", type=Path, help="MCP Registry version response")
    parser.add_argument("--check", type=Path, help="Compare against a saved report")
    args = parser.parse_args()
    try:
        report = verify(args.folder, *(json.loads(path.read_bytes())
                                       for path in (args.release, args.hosted, args.registry)))
        if args.check:
            require(json.loads(args.check.read_bytes()) == report, "Saved report differs from verified release")
            print(f"Verified v{report['version']}, {len(report['assets'])} assets and five native binaries")
        else:
            print(json.dumps(report, sort_keys=True, indent=2))
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
