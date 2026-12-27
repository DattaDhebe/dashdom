"""Replay saved v1 benchmark evidence in memory with Python 3.11+.

Source hashes accept the recorded files with LF or CRLF checkout endings.
Raw logs, archives and executables must match byte for byte. No browser runs
and no report is overwritten. Use --dist for the two local packages and
--ci-dist for the three hosted packages from the recorded CI run.
"""

import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "benchmarks"))
from report import analyze

LINUX = "linux-whpx/packaged"
WINDOWS = "windows-gnu-current"
CI = "ci-56380eb"
V1_COMMIT = "88cc799a7edb757e822ae6a9b56f23383bc91d03"
CI_ARCHIVES = {
    f"{CI}/Linux-X64": "dashdom-0.1.0-x86_64-unknown-linux-gnu.tar.gz",
    f"{CI}/macOS-ARM64": "dashdom-0.1.0-aarch64-apple-darwin.tar.gz",
    f"{CI}/Windows-X64": "dashdom-0.1.0-x86_64-pc-windows-msvc.zip",
}
LOGS = {
    LINUX: "079b632c39def71de2e36f49a96a67342f69b7ad0891d211b5cce37a552fb547",
    WINDOWS: "da02b4a55a55f37a4f0e1b101ca9dbf4dec6c04aebc1c02ee3211e5ed9d304a6",
    "linux-whpx/smoke": "7a06b2e73c1a57caa29f0047aa38c5ca59c4da653171fc5de7031f80015c1aeb",
    "linux-whpx/first": "0c2115afd1b3e080c1ae69f5a9a5a887a224e08b459d6500e3be26db02d659f9",
    "windows-gnu": "825fda7aa6fe3b1d36ec6a71a6c90d78bebadbeb35d3b2eac2f1389d1d8591c9",
    f"{CI}/Linux-X64": "97643e9889befca4d63f88c7167bbcd2a69c700ddb3331d272686a71ff2a4a8b",
    f"{CI}/macOS-ARM64": "389b5525e290140737e094524eff7bc7263e482aac4fe56d269d966bdcd74f47",
    f"{CI}/Windows-X64": "ac7b5e00913136a2f150579ebda4af504ceadec6fda9d172badaae40ec6fafd5",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def v1_sources():
    # Read the measured tree without switching branches or modifying the checkout.
    try:
        result = subprocess.run(
            ["git", "archive", "--format=zip", V1_COMMIT, "--", "Cargo.toml", "Cargo.lock", "src"],
            cwd=ROOT, capture_output=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(
            f"v1 commit {V1_COMMIT} unavailable. Use --v1-source PATH to a v1 export."
        ) from error
    return zipfile.Path(zipfile.ZipFile(io.BytesIO(result.stdout)))


def check_sources(meta, source=ROOT):
    files = {"Cargo.lock": meta["cargo_lock"], **meta["sources"]}
    # Check the exact driver used here as well as the original browser sources.
    for name, expected in meta["harness"].items():
        check_digest(ROOT / "benchmarks" / name, expected)
    for name, expected in files.items():
        check_digest(source / name, expected)


def check_digest(path, expected):
    lf = path.read_bytes().replace(b"\r\n", b"\n")
    if expected not in (sha(lf), sha(lf.replace(b"\n", b"\r\n"))):
        raise ValueError(f"source hash mismatch for {path.name}")


def comparable(report):
    # Python 3.12 changed float summation. Compare CPU totals to the nearest
    # nanosecond and preserve every other statistic exactly.
    def normalize(obj):
        if obj.get("cpu_s") is not None:
            obj["cpu_s"] = round(obj["cpu_s"], 9)
        return obj

    return json.loads(report, object_hook=normalize)


def replay(name, digest, source):
    folder = ROOT / "docs/results" / name
    raw = (folder / "raw.jsonl").read_bytes()
    if sha(raw) != digest:
        raise ValueError(f"raw log hash mismatch for {name}")
    events = [json.loads(line) for line in raw.splitlines()]
    meta = events[0]
    packaged = name in (LINUX, WINDOWS, "linux-whpx/smoke") or name in CI_ARCHIVES
    if packaged:
        check_sources(meta, source)
    result = analyze(events)
    if not result["clean"] or not result["correct"] or result["accepted"] != (meta["mode"] == "compare"):
        raise ValueError(f"failed benchmark checks for {name}")
    if comparable(json.dumps(result)) != comparable((folder / "report.json").read_bytes()):
        raise ValueError(f"report differs from the replay for {name}")
    print(f"Verified {name} " + ("and v1 sources" if packaged else "(historical)"))
    return meta["binaries"]["dashdom"]["sha256"]


def check_archive(path, executable_sha):
    sidecar = path.with_name(path.name + ".sha256").read_text(encoding="ascii").split()
    if sidecar != [sha(path.read_bytes()), path.name]:
        raise ValueError(f"checksum mismatch for {path}")
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            if archive.namelist().count("dashdom.exe") != 1:
                raise ValueError(f"expected one dashdom.exe in {path}")
            actual = sha(archive.read("dashdom.exe"))
    else:
        with tarfile.open(path, "r:gz") as archive:
            entries = [m for m in archive if m.name == "dashdom"]
            if len(entries) != 1 or not entries[0].isfile() or not entries[0].mode & 0o111:
                raise ValueError(f"expected one executable dashdom in {path}")
            actual = sha(archive.extractfile(entries[0]).read())
    if actual != executable_sha:
        raise ValueError(f"executable differs from the measured build in {path}")
    print(f"Verified {path.name} and its measured executable")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v1-source", type=Path, help="exported v1 source tree for shallow or offline checkouts")
    parser.add_argument("--dist", type=Path, help="directory with the measured Linux musl and Windows GNU packages")
    parser.add_argument("--ci-dist", type=Path, help="directory with all three native CI packages from 56380eb")
    args = parser.parse_args()
    source = args.v1_source or v1_sources()
    binaries = {name: replay(name, digest, source) for name, digest in LOGS.items()}
    if binaries[LINUX] != binaries["linux-whpx/smoke"]:
        raise ValueError("Linux smoke and paired runs used different executables")
    if args.dist:
        check_archive(args.dist / "dashdom-0.1.0-x86_64-unknown-linux-musl.tar.gz", binaries[LINUX])
        check_archive(args.dist / "dashdom-0.1.0-x86_64-pc-windows-gnu.zip", binaries[WINDOWS])
    if args.ci_dist:
        for name, archive in CI_ARCHIVES.items():
            check_archive(args.ci_dist / archive, binaries[name])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as error:
        sys.exit(f"Verification failed. {error}")
