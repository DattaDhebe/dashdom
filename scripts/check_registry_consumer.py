"""Check the reviewed v2.1.1 SDK candidates. Downloads and offline installs are separate."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_installed_sdk as sdk
from check_release import require
from package_wheel import TAGS
from prepare_registry import python_candidate

# Replay the actual review independently of the current development version.
OLD, NEW = "2.1.0", "2.1.1"
RESULTS = Path(__file__).resolve().parents[1] / "docs/results"
REVIEW = RESULTS / "launch/packages/candidates.json"


def record(version):
    return RESULTS / f"v{version}/packages.json"


def download(folder, host):
    """Get just the two original wheels and tarballs from the project's releases."""
    folder.mkdir(parents=True, exist_ok=False)
    for version in (OLD, NEW):
        report = json.loads(record(version).read_bytes())
        require(report["version"] == version, "Wrong release record")
        for suffix in (f"-py3-none-{TAGS[host]}.whl", ".tgz"):
            name = f"dashdom-{version}{suffix}"
            dest = folder / name
            url = f"https://github.com/DattaDhebe/dashdom/releases/download/v{version}/{name}"
            subprocess.run(["curl", "--disable", "--fail", "--location", "--silent", "--show-error",
                            "--proto", "=https", "--proto-redir", "=https", "--retry", "3", "--output",
                            str(dest), url], check=True, timeout=180)
            sdk.verify_digest(dest, report["assets"][name])


def stage(folder, output, host):
    """Verify both source pairs before rebuilding only the current host's review wheel."""
    originals = output / "originals"
    originals.mkdir()
    wheel, tarball, version, worker = sdk.stage_release(folder, record(NEW), originals, host)
    _, _, previous, _ = sdk.stage_release(folder, record(OLD), output, host, before=NEW)
    review = json.loads(REVIEW.read_bytes())
    require((previous, version, review["version"]) == (OLD, NEW, NEW)
            and review["stage"] == "local review only"
            and review["executables"][host] == worker, "Wrong candidate identity")
    candidate = output / wheel.name
    with ZipFile(wheel) as source:
        python_candidate(source, candidate, version=NEW)
    tarball.rename(output / tarball.name)
    for asset in (candidate, output / tarball.name):
        sdk.verify_digest(asset, review["assets"][asset.name])
    return dict(platform=host, previous=OLD, version=NEW, native_sha256=worker,
                wheel_sha256=review["assets"][candidate.name], npm_sha256=review["assets"][tarball.name])


def verify(folder, uv=None):
    host = sdk.native_host()
    require(host in TAGS, "Unsupported native host")
    with TemporaryDirectory(prefix="dashdom-review-") as temp:
        staged = Path(temp)
        result = stage(folder, staged, host)
        for previous in (None, record(OLD)):
            sdk.check(None, uv, published=staged, record=REVIEW,
                      previous_record=previous, verify_uninstall=True)
        return dict(result, fresh=True, upgrade=True, uninstall=True,
                    clients=["Python", "Node"], profiles=["Reader", "browser"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--download", type=Path, help="Download four fixed GitHub assets to a new directory")
    mode.add_argument("--verify", type=Path, help="Use only cached files and loopback fixtures")
    parser.add_argument("--uv", type=Path, help="Optional local uv executable for embedded Python")
    args = parser.parse_args()
    if args.download:
        download(args.download, sdk.native_host())
    else:
        print("DASHDOM_CANDIDATE_OK", json.dumps(verify(args.verify, args.uv.resolve(strict=True) if args.uv else None)))
