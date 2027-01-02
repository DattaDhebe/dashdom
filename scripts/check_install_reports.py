"""Verify saved native install reports offline. Python 3.11+, no downloads or execution."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_launch_install import ANSWER, SELECTOR
from launch_install import Failure, PINS, ROOT, TARGETS, VERSION, require

SAVED = ROOT / "docs/results/launch/installs"
LOCAL = {"windows-x64.json": "win32-x64", "linux-x64.json": "linux-x64", "linux-arm64.json": "linux-arm64"}
RUNNERS = {"ubuntu-24.04": "linux-x64", "ubuntu-24.04-arm": "linux-arm64", "windows-latest": "win32-x64",
           "macos-15": "darwin-arm64", "macos-15-intel": "darwin-x64"}
GUEST = "linux-arm64-guest.json"
TOOLS = len(json.loads((ROOT / "scripts/v1_contract.json").read_bytes()))
HISTORIC_PINS = json.loads((ROOT / "docs/results/v2.1.1/packages.json").read_bytes())
HISTORIC_VERSION = HISTORIC_PINS["version"]


def release_archive_name(version, target):
    from launch_install import TARGETS as extensions
    return f"dashdom-{version}-{extensions[target]}"


def unique(pairs):
    data = dict(pairs)
    require(len(pairs) == len(data), "Duplicate JSON field.")
    return data


def read(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 32768,
            "Expected a regular install report up to 32 KiB.")
    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    require(isinstance(data, dict), "Expected an install report object.")
    return data


def utc(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|\+00:00)", value),
            "Expected a UTC timestamp with second precision.")
    return datetime.fromisoformat(value)


def validate(row, target, hosted=False, since=None, pins=HISTORIC_PINS, version=HISTORIC_VERSION):
    system, cpu = target.split("-")
    os_name, arch, python = row.get("os"), row.get("architecture"), row.get("python")
    prefix = {"linux": "Linux-", "darwin": "macOS-", "win32": "Windows-"}[system]
    machines = {"x64": ("amd64", "x86_64"), "arm64": ("aarch64", "arm64")}
    require(isinstance(arch, str) and arch.lower() in machines[cpu] and isinstance(os_name, str)
            and os_name.startswith(prefix) and (system == "win32" or f"-{arch}-" in os_name)
            and isinstance(python, str) and re.fullmatch(r"3\.13\.\d+", python),
            f"{target}: unexpected OS, architecture or Python version.")
    completed = utc(row.get("completed_utc"))
    if hosted:
        require(completed >= utc("2027-01-01T00:00:00Z") and (since is None or completed >= since)
                and completed <= datetime.now(timezone.utc) + timedelta(minutes=5),
                f"{target}: stale or future hosted report.")
    else:
        require(completed.date().isoformat() == "2027-01-01", f"{target}: unexpected local capture date.")
    # Only the Windows offline check validated other targets' archives.
    # Those hashes cannot stand in for an execution on the other machines.
    archives = {}
    for key in (TARGETS if target == "win32-x64" and not hosted else [target]):
        name = release_archive_name(version, key)
        archives[key] = dict(file=name, sha256=pins["assets"][name], executable_sha256=pins["executables"][key])
    expected = dict(
        version=version, release_commit=pins["commit"], os=os_name, architecture=arch, python=python,
        executed_target=target, archives_verified=archives, source="GitHub Releases" if hosted else "local archives",
        completed_utc=row["completed_utc"], cli=dict(selector=SELECTOR, scripts_off="Loading", scripts_on=ANSWER),
        reader=dict(preview_applied=True, tools=1, extraction="Loading", protocol="2025-11-25", clean_exits=2),
        browser=dict(preview_applied=True, tools=TOOLS, extraction=ANSWER, protocol="2025-11-25", clean_exits=2),
        consumer=dict(workspace="disposable", outputs=[f"version={version}", "matches=1"], verified_path=True,
                      expected_failures=["checksum mismatch", "Selector not found", "did not match", "timed out"]))
    require(row.keys() == expected.keys(), f"{target}: unexpected or missing fields.")
    for field, value in expected.items():
        # Comparing JSON also distinguishes a boolean from an integer count.
        require(json.dumps(row[field], sort_keys=True) == json.dumps(value, sort_keys=True),
                f"{target}: unexpected {field}.")


def check(folder=SAVED, hosted=None, since=None, hosted_pins=None, hosted_version=None):
    require(HISTORIC_PINS["version"] == HISTORIC_VERSION
            and HISTORIC_PINS["commit"] == "48b2e6520eba4cff2086258fd8ef36a97d53e4e4"
            and set(RUNNERS.values()) == set(TARGETS) == set(HISTORIC_PINS["executables"]), "Release identity changed.")
    require({p.name for p in folder.glob("*.json")} == {*LOCAL, GUEST}, "Missing or extra local install report.")
    for filename, target in LOCAL.items():
        validate(read(folder / filename), target)
    guest = read(folder / GUEST)
    run = guest["first_attempt"]
    require(run["report"] == "linux-arm64.json" and type(run["exit_status"]) is int and run["exit_status"] == 0
            and run["report_sha256"] == hashlib.sha256((folder / "linux-arm64.json").read_bytes()).hexdigest()
            and guest["guest"]["interfaces"] == ["lo"] and guest["guest"]["host_mounts"] is False,
            "ARM64 guest record does not match the saved run.")
    if hosted is None:
        return
    paths = {hosted / f"native-{runner}/native.json": target for runner, target in RUNNERS.items()}
    require(set(hosted.rglob("*.json")) == set(paths), "Expected one native.json per runner in five artifact folders.")
    for path, target in paths.items():
        validate(read(path), target, hosted=True, since=since,
                 pins=hosted_pins or PINS, version=hosted_version or VERSION)


def check_recorded_hosted(folder=SAVED / "hosted"):
    """Replay the five captured job outputs, independently of any new workflow run."""
    manifest = folder / "manifest.json"
    record = read(manifest)
    require(hashlib.sha256(manifest.read_bytes()).hexdigest() ==
            "258f87c7e88d6d5f615c50edbbb87faab9c6380ff0b9934a56a184501bffa4c0",
            "Recorded workflow manifest changed.")
    reports = folder / str(record["run_id"])
    check(hosted=reports, since=utc("2027-01-01T21:48:47Z"),
          hosted_pins=HISTORIC_PINS, hosted_version=HISTORIC_VERSION)
    for runner in RUNNERS:
        job = record["jobs"][f"native ({runner})"]
        path = reports / f"native-{runner}" / "native.json"
        require(job["status"] == "success"
                and hashlib.sha256(path.read_bytes()).hexdigest() == job["report_sha256"]
                and utc(read(path)["completed_utc"]) >= datetime.fromisoformat(job["started_utc"]),
                f"{runner}: recorded job and report differ.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hosted", type=Path, help="Also check five extracted native-<runner>/native.json files.")
    parser.add_argument("--since", help="Reject hosted results predating the workflow start, e.g. 2027-01-01T18:00:00Z.")
    args = parser.parse_args()
    if args.since is not None and args.hosted is None:
        parser.error("--since requires --hosted")
    try:
        check_recorded_hosted()
        check(hosted=args.hosted, since=utc(args.since) if args.since is not None else None)
    except Failure as error:
        parser.error(str(error))
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        parser.error("Unreadable or malformed install evidence.")
    print(f"Verified v{HISTORIC_VERSION} saved reports for Windows x64, Linux x64 and emulated Linux ARM64.")
    print(f"Verified all five stored v{HISTORIC_VERSION} GitHub Actions reports from run 53204738666.")
    if args.hosted is not None:
        print(f"Verified five v{VERSION} release-download reports. Confirm the workflow run and artifact origin separately.")
