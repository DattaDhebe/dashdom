"""Stage verified release files for maintainer review. Never contacts a registry."""
import argparse
from base64 import urlsafe_b64encode
import csv
from copy import copy
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_release import NOTICES, REPO, check_sdk, read_member, require, sdk_sources
from package_wheel import TAGS, VERSION, read_archives, verify_release
from verify_published import check_file, read_report

ID = "DattaDhebe.DashDOM"
DIST = f"dashdom-{VERSION}"
RECORDS = ROOT / "docs/results" / f"v{VERSION}"


def lf(data):
    return data.replace(b"\r\n", b"\n")


def record_digest(data):
    return "sha256=" + urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()


def python_candidate(wheel, path, *, version=None):
    """Copy verified wheels intact. Only v2.1.1 needs an unsigned metadata repair."""
    version = VERSION if version is None else version
    record = f"dashdom-{version}.dist-info/RECORD"
    metadata = f"dashdom-{version}.dist-info/METADATA"
    header, separator, text = wheel.read(metadata).partition(b"\n\n")
    require(separator and text.strip(), "Missing wheel description")
    types = BytesParser().parsebytes(header).get_all("Description-Content-Type", [])
    if types or version != "2.1.1":
        require(types == ["text/plain"], "Expected exactly one text/plain wheel description type")
        with open(wheel.filename, "rb") as source, path.open("xb") as output:
            shutil.copyfileobj(source, output)
        return

    # Preserve every native payload, client, permission and timestamp.
    # The v2.1.1 review copy needs a fresh RECORD for its changed METADATA.
    lines = []
    with ZipFile(path, "x") as output:
        for item in wheel.infolist():
            if item.filename == record:
                continue
            data = wheel.read(item)
            if item.filename == metadata:
                data = header + b"\nDescription-Content-Type: text/plain" + separator + text
            output.writestr(copy(item), data)
            lines.append(f"{item.filename},{record_digest(data)},{len(data)}\n")
        output.writestr(copy(wheel.getinfo(record)), "".join(lines) + record + ",,\n")


def check_wheel(wheel, platform, binary, notices, license_text, sources):
    info = DIST + ".dist-info"
    meta = BytesParser().parsebytes(wheel.read(f"{info}/METADATA"))
    require((meta["Name"], meta["Version"], meta["License-Expression"]) == ("dashdom", VERSION, "MIT")
            and set(meta.get_all("License-File", [])) == {"LICENSE", NOTICES}, "Unexpected wheel metadata")
    tag = "py3-none-" + TAGS[platform]
    require(f"Tag: {tag}" in wheel.read(f"{info}/WHEEL").decode().splitlines(), "Unexpected wheel tag")
    check_sdk(wheel, sources)
    exe = "dashdom.exe" if platform == "win32-x64" else "dashdom"
    require(wheel.read(f"{DIST}.data/scripts/{exe}") == binary
            and lf(wheel.read(f"{info}/licenses/LICENSE")) == license_text
            and wheel.read(f"{info}/licenses/{NOTICES}") == notices, "Wheel payload mismatch")
    record = f"{info}/RECORD"
    entries = list(csv.reader(wheel.read(record).decode().splitlines()))
    seen = set()
    for path, digest, size in entries:
        require(path not in seen, "Duplicate RECORD entry")
        seen.add(path)
        if path == record:
            require(digest == size == "", "RECORD should omit its own digest")
        else:
            data = wheel.read(path)
            require(digest == record_digest(data) and size == str(len(data)), "Incorrect RECORD digest or size")
    require(seen == set(wheel.namelist()) and len(seen) == len(wheel.namelist()), "Incomplete wheel RECORD")


def manifest_files(archive, windows_digest):
    names = {ID + suffix for suffix in (".installer.yaml", ".locale.en-US.yaml", ".yaml")}
    require(set(archive.namelist()) == names and len(archive.namelist()) == 3, "Unexpected WinGet archive")
    files = {}
    for name in sorted(names):
        data = archive.read(name)
        source = ROOT / "docs/winget" / ID / VERSION / name
        require(lf(data) == lf(source.read_bytes()), "WinGet manifest drift")
        lines = data.decode().splitlines()
        require("PackageIdentifier: " + ID in lines and "PackageVersion: " + VERSION in lines,
                "Wrong WinGet package")
        if name.endswith("installer.yaml"):
            url = f"{REPO}/releases/download/v{VERSION}/{DIST}-x86_64-pc-windows-msvc.zip"
            require({"- Architecture: x64", "- RelativeFilePath: dashdom.exe",
                     "  InstallerUrl: " + url, "  InstallerSha256: " + windows_digest.upper()} <= set(lines),
                    "Unexpected WinGet target")
        files[name] = data
    return files


def check_crate(path, commit):
    # Cargo normalizes its generated manifest. Compare the original manifest,
    # lockfile, license and all source files to the release, independent of HEAD.
    source = subprocess.check_output(
        ["git", "archive", "--format=tar", commit, "Cargo.toml", "Cargo.lock", "src", "LICENSE"], cwd=ROOT)
    with tarfile.open(fileobj=BytesIO(source)) as tag, tarfile.open(path, "r:gz") as crate:
        package = tomllib.loads(read_member(crate, f"{DIST}/Cargo.toml", 128 * 1024).decode())["package"]
        require((package["name"], package["version"], package["license"]) == ("dashdom", VERSION, "MIT"),
                "Wrong crate metadata")
        names = crate.getnames()
        require(len(names) == len(set(names)) and all(name.startswith(DIST + "/") for name in names),
                "Unexpected crate paths")
        for entry in tag:
            if entry.isfile():
                name = entry.name + (".orig" if entry.name == "Cargo.toml" else "")
                require(lf(read_member(crate, DIST + "/" + name, 4 << 20)) == lf(tag.extractfile(entry).read()),
                        f"Release source differs in {name}")


def stage(downloads, crate, folder):
    record = read_report(RECORDS / "packages.json")
    source = read_report(RECORDS / "provenance.json")
    commit = subprocess.check_output(["git", "rev-parse", f"refs/tags/v{VERSION}^{{commit}}"],
                                     cwd=ROOT, text=True).strip()
    require(record["version"] == source["version"] == VERSION and source["ci"] == record["commit"] == commit,
            "Release identity mismatch")
    check_crate(crate, commit)
    verify_release(downloads)
    assets = record["assets"]
    files = [DIST + ".tgz", DIST + "-winget.zip", DIST + ".cdx.json",
             *(f"{DIST}-py3-none-{tag}.whl" for tag in TAGS.values())]
    for name in files:
        check_file(downloads / name, assets[name])
        shutil.copyfile(downloads / name, folder / name)
        check_file(folder / name, assets[name])
    shutil.copyfile(crate, folder / (DIST + ".crate"))
    license_text = lf(subprocess.check_output(["git", "show", f"{commit}:LICENSE"], cwd=ROOT))
    (folder / "LICENSE").write_bytes(license_text)
    sources = sdk_sources(commit)
    candidates = folder / "candidates"
    candidates.mkdir()
    shutil.copyfile(folder / (DIST + ".tgz"), candidates / (DIST + ".tgz"))
    with tarfile.open(folder / (DIST + ".tgz"), "r:gz") as node:
        metadata = json.loads(read_member(node, "package/package.json", 65536))
        require((metadata["name"], metadata["version"], metadata["license"]) == ("dashdom", VERSION, "MIT")
                and metadata["bin"] == {"dashdom": "bin/dashdom.cjs"} and "scripts" not in metadata
                and lf(read_member(node, "package/LICENSE", 65536)) == license_text, "Unexpected npm metadata")
        check_sdk(node, sources)
        for platform, binary, notices in read_archives(downloads, VERSION):
            require(sha256(binary).hexdigest() == record["executables"][platform], "Native release mismatch")
            exe = "dashdom.exe" if platform == "win32-x64" else "dashdom"
            for name, data in ((exe, binary), (NOTICES, notices)):
                require(read_member(node, f"package/native/{platform}/{name}", len(data)) == data,
                        f"Unexpected npm payload for {platform}")
            (folder / f"{platform}-{NOTICES}").write_bytes(notices)
            name = f"{DIST}-py3-none-{TAGS[platform]}.whl"
            with ZipFile(folder / name) as wheel:
                check_wheel(wheel, platform, binary, notices, license_text, sources)
                python_candidate(wheel, candidates / name)
            with ZipFile(candidates / name) as wheel:
                check_wheel(wheel, platform, binary, notices, license_text, sources)
    candidate_record = dict(version=VERSION, stage="local review only", executables=record["executables"],
                            assets={p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(candidates.iterdir())})
    (folder / "candidates.json").write_text(json.dumps(candidate_record, indent=2) + "\n",
                                           encoding="utf-8", newline="\n")
    with ZipFile(folder / (DIST + "-winget.zip")) as archive:
        manifests = manifest_files(archive, assets[DIST + "-x86_64-pc-windows-msvc.zip"])
        path = folder / "manifests/d/DattaDhebe/DashDOM" / VERSION
        path.mkdir(parents=True)
        for name, data in manifests.items():
            (path / name).write_bytes(data)
    for name in ("packages.json", "provenance.json"):
        shutil.copyfile(RECORDS / name, folder / name)
    digests = {file.relative_to(folder).as_posix(): sha256(file.read_bytes()).hexdigest()
               for file in sorted(folder.rglob("*")) if file.is_file()}
    (folder / "SHA256SUMS-review").write_text("".join(f"{sha}  {name}\n" for name, sha in digests.items()),
                                               encoding="utf-8", newline="\n")
    return dict(version=VERSION, release_commit=commit, release_assets=files,
                local_crate=DIST + ".crate", sha256=digests)


def prepare(downloads, crate, output):
    require(not output.exists() and not output.is_symlink(), "Choose a new review directory")
    with TemporaryDirectory(dir=output.parent) as temp:
        folder = Path(temp) / "review"
        folder.mkdir()
        report = stage(downloads, crate, folder)
        folder.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("downloads", type=Path, help=f"Local v{VERSION} release files")
    parser.add_argument("crate", type=Path, help="Crate freshly packaged from the matching tag")
    parser.add_argument("output", type=Path, help="New folder for local review only")
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.downloads, args.crate, args.output), indent=2))
    except (OSError, ValueError, KeyError, BadZipFile, tarfile.TarError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
