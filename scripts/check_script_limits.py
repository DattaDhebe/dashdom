"""Verify the Windows v2.0.2 and v2.1.0 script-limit reports offline.

By default compare the reports with the published package manifests.
With --zips BEFORE AFTER also hash both ZIPs and their dashdom.exe members.
No binaries are extracted or run.
"""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import sys
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "benchmarks/compat")]
from check_crawl_recovery import REFERENCES, compact
from compare_rebuilds import load, require
import script_limits

RESULTS = ROOT / "docs/results"
BEFORE, AFTER = "2.0.2", "2.1.0"
FIXTURES = "3a596e25c286bfbcb9c4043a7f71fe698f3868236c6220282df0a07b74b1b4eb"
CASES = ("ordered_64", "ordered_80", "ordered_96", "ordered_97", "module_after_await")


def package(results, version, archive=None):
    folder = results / ("v" + version)
    manifest = load(folder / "packages.json")
    source = load(folder / "provenance.json")
    name = f"dashdom-{version}-x86_64-pc-windows-msvc.zip"
    digest = manifest["assets"][name]
    native = manifest["executables"]["win32-x64"]
    require(version == manifest["version"] == source["version"]
            and re.fullmatch("[0-9a-f]{40}", manifest["commit"]) and manifest["commit"] == source["ci"]
            and all(re.fullmatch("[0-9a-f]{64}", h) for h in (digest, native)),
            f"Invalid Windows package identity for v{version}")
    if archive is not None:
        with archive.open("rb") as stream:
            require(file_digest(stream, "sha256").hexdigest() == digest, f"Wrong ZIP for v{version}")
            stream.seek(0)
            with ZipFile(stream) as z:
                require(z.namelist().count("dashdom.exe") == 1, "Expected exactly one dashdom.exe")
                member = z.getinfo("dashdom.exe")
                require(0 < member.file_size <= 128 << 20, "Invalid executable size")
                with z.open(member) as binary:
                    require(file_digest(binary, "sha256").hexdigest() == native,
                            f"Wrong executable in v{version} ZIP")
    return digest, native


def check_report(path, version, native):
    with path.open("rb") as stream:
        raw = stream.read(8193)
    require(len(raw) <= 8192, f"Oversized v{version} report")
    data = json.loads(raw.decode("ascii"))
    # Derive the release contract independently of both the recorded target
    # matrix and the collector's expected() function.
    baseline = version == BEFORE
    profiles = dict(strict=dict(max_scripts=64, recover_scripts=False),
                    recover=dict(max_scripts=64 if baseline else 96, recover_scripts=True))
    cases = {}
    for case in CASES:
        strict = "read" if case == "ordered_64" else "javascript"
        recover = strict if baseline or case == "ordered_97" else "read"
        cases[case] = dict(strict=strict, recover=recover)
    reads = {mode: sum(row[mode] == "read" for row in cases.values()) for mode in profiles}
    engines = dict(dashdom=dict(version="dashdom " + version, profiles=profiles, cases=cases,
                                expected=cases, successful_reads=reads, passed=True))
    for name in REFERENCES:
        number = data["engines"][name]["version"]
        require(re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,4}", number),
                f"Invalid browser version for {name}")
        engines[name] = dict(version=number, passed=True,
                             cases={key: dict(static="pass", scripted="pass") for key in CASES})
    expected = dict(format="dashdom-local-script-limits-v1", public_corpus_credit=0,
                    baseline=baseline, dashdom_sha256=native, fixture_sha256=FIXTURES,
                    engines=engines, verified_by_all=True)
    # Exact collector serialization also rejects duplicate keys, extra fields
    # and booleans substituted for integer counts.
    encoded = compact(expected, sort=True)
    require(raw in (encoded + b"\n", encoded + b"\r\n"), f"Unexpected v{version} script-limit evidence")
    return {name: engines[name]["version"] for name in REFERENCES}


def verify(results=RESULTS, zips=None):
    require(script_limits.suite_digest() == FIXTURES and tuple(script_limits.CASES) == CASES,
            "Changed script-limit fixtures")
    before, after = (None, None) if zips is None else zips
    old_zip, old_exe = package(results, BEFORE, before)
    new_zip, new_exe = package(results, AFTER, after)
    require(old_zip != new_zip and old_exe != new_exe, "Expected distinct releases")
    folder = results / ("v" + AFTER)
    prior = check_report(folder / "script-limits-baseline.json", BEFORE, old_exe)
    current = check_report(folder / "script-limits.json", AFTER, new_exe)
    require(prior == current, "Reference browser versions differ across releases")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zips", nargs=2, type=Path, metavar=("BEFORE", "AFTER"))
    args = parser.parse_args()
    try:
        verify(zips=args.zips)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, RuntimeError, BadZipFile) as error:
        sys.exit(f"Script-limit check failed: {error}")
    print("Verified v2.0.2 and v2.1.0 script-limit reports, five matched references and package pins")
    if args.zips:
        print("Both Windows ZIP files and executable members matched the published SHA-256 digests")
