"""Verify the original Windows crawl study or a later ZIP against the same cases."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import sys
from uuid import uuid4

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs/results"
ARCHIVE = RESULTS / "recovery"
BEFORE, AFTER = "2.0.0", "2.0.1"
FIXTURES = "3f818070ff5161c689f32d430fc2f0162f331b92b208b8f0d5a7c5ea8f7af419"
BASELINE = {
    "healthy": "pass",
    "startup_listeners": "read_failed",
    "missing_static_import": "read_failed",
    "late_classic_exception": "read_failed",
    "late_classic_missing": "diagnostics",
}
REFERENCES = {
    "chrome": "Chrome for Testing",
    "edge": "Edge",
    "brave": "Brave",
    "firefox": "Playwright Firefox",
    "webkit": "Playwright WebKit",
}
LABELS = {
    "healthy": "Healthy page",
    "startup_listeners": "Later readiness listeners",
    "missing_static_import": "Independent module after HTTP 404",
    "late_classic_exception": "Throwing classic and delayed window load",
    "late_classic_missing": "Missing classic and fallback",
}


def compact(obj, *, sort=False):
    return json.dumps(obj, sort_keys=sort, separators=(",", ":"), allow_nan=False).encode("ascii")


def load_fixtures():
    runner = runpy.run_path(str(ROOT / "benchmarks/compat/recovery.py"))
    payload = [runner[key] for key in ("CASES", "RESOURCES", "CSP")]
    if hashlib.sha256(compact(payload, sort=True)).hexdigest() != FIXTURES:
        raise ValueError("The benchmark fixtures or expected counter values changed")
    if list(runner["CASES"]) != list(BASELINE):
        raise ValueError("The benchmark case order changed")
    return runner["CASES"]


def package_digest(version):
    manifest = RESULTS / ("v" + version) / "packages.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    digest = data["executables"]["win32-x64"]
    asset = data["assets"][f"dashdom-{version}-x86_64-pc-windows-msvc.zip"]
    if data["version"] != version or not all(re.fullmatch("[a-f0-9]{64}", x) for x in (asset, digest)):
        raise ValueError(f"Invalid Windows package manifest for v{version}")
    return digest


def check(raw, version, cases):
    # Round trip the original compact serialization to reject duplicate keys,
    # extra whitespace and hidden data. The original byte sequence is preserved.
    if len(raw) > 8192:
        raise ValueError(f"Oversize v{version} report")
    data = json.loads(raw.decode("ascii"))
    encoded = compact(data)
    if raw not in (encoded + b"\n", encoded + b"\r\n"):
        raise ValueError(f"v{version} must be an unmodified --output file")
    if data["dashdom_sha256"] != package_digest(version):
        raise ValueError(f"v{version} binary does not match the published Windows executable")
    if data["fixture_sha256"] != FIXTURES:
        raise ValueError(f"v{version} fixture digest mismatch")
    release = version != BEFORE
    engines = {
        "dashdom": dict(version="dashdom " + version, passed=release,
                        cases={k: dict(strict="pass", recover="pass" if release else BASELINE[k])
                               for k in cases})
    }
    if release:
        for name in REFERENCES:
            number = data["engines"][name]["version"]
            if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,4}", number):
                raise ValueError(f"Invalid browser version for {name}")
            engines[name] = dict(version=number, passed=True,
                                 cases={k: dict(static="pass", scripted="pass") for k in cases})
    expected = dict(format="dashdom-local-recovery-v1", public_corpus_credit=0,
                    dashdom_sha256=data["dashdom_sha256"], fixture_sha256=FIXTURES,
                    expected_strict_read_failures=[k for k, v in cases.items() if v["strict_failure"]],
                    engines=engines, verified_by_all=True if release else None)
    # A JSON boolean must never be accepted as a zero or one.
    if compact(data, sort=True) != compact(expected, sort=True):
        raise ValueError(f"Unexpected v{version} fields, browser set, case status or control outcome")
    return data


def readme(cases, release):
    rows = []
    for key, test in cases.items():
        issues = test["issues"]
        strict = "JS error" if test["strict_failure"] else "Read"
        rows.append(f"| {LABELS[key]} | {strict} | `{BASELINE[key]}` | `pass` | "
                    f"`{test['expected']}` | {issues['exceptions']} | {issues['failed_sources']} |")
    browsers = ", ".join(f"{label} {release['engines'][key]['version']}" for key, label in REFERENCES.items())
    return rf"""# Script recovery on Windows x64

DashDOM passed **1 of 5** checks with `--recover-scripts` in
[v2.0.0](v2.0.0.json) and **5 of 5** in [v2.0.1](v2.0.1.json).
Both versions passed all five strict controls with recovery disabled.
Three controls require a JavaScript error and no extracted text.

| Case | Strict result | v2.0.0 recovery | v2.0.1 recovery | Expected text | Exceptions | Failed sources |
| --- | --- | --- | --- | --- | ---: | ---: |
{chr(10).join(rows)}

Each check starts with `Wait` in the same document. A recovery pass requires the
expected text, the exact counters above, zero blocked sources and the expected
loopback requests. A `read_failed` result means the scripted read failed or did
not initialize. The `diagnostics` result means the fallback text matched but
the counters did not. The reports store verdicts. Expected text and counters
come from the [fixtures](../../../benchmarks/compat/recovery.py).

Only the v2.0.1 run included the five reference browsers. All five matched
the static and scripted text on every fixture. The browser versions reported
by Playwright were {browsers}. Brave reports its Chromium version.

These are local behavior checks. They add zero public websites to the
compatibility score and measure no rendering, timing or hardware performance.

## Reproduce

Download the Windows x64 ZIP for [v2.0.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.0)
and [v2.0.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.1). Verify
the ZIP digest under `assets` and the extracted executable under
`executables.win32-x64` in the [v2.0.0 manifest](../v2.0.0/packages.json)
and [v2.0.1 manifest](../v2.0.1/packages.json). Match the executable digest
to each report's `dashdom_sha256`.

From the repository root, use Python 3.11 or later with Playwright, its Firefox
and WebKit builds, and installed Edge. Supply your paths for Chrome for Testing
and Brave. Use fresh output names. The baseline exits with status 1 because four
recovery checks fail. The release exits with status 0 when all checks pass.

```powershell
python benchmarks/compat/recovery.py --dashdom .\v2.0.0\dashdom.exe --output before.json
python benchmarks/compat/recovery.py --dashdom .\v2.0.1\dashdom.exe --output after.json `
  --browser chrome --chrome "C:\path\to\chrome.exe" --browser edge `
  --browser brave --brave "C:\path\to\brave.exe" --browser firefox --browser webkit
```

Both reports use fixture SHA-256 `{FIXTURES}`.
Recompute it without launching a browser from the repository root.

```python
import hashlib, json, runpy
r = runpy.run_path("benchmarks/compat/recovery.py")
payload = [r["CASES"], r["RESOURCES"], r["CSP"]]
encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
print(hashlib.sha256(encoded).hexdigest())
```
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="Check a saved v2.0.0 DashDOM-only report")
    parser.add_argument("--release", type=Path, help="Also check a saved v2.0.1 five-browser report")
    parser.add_argument("--publish", action="store_true", help="Write both checked inputs to a new archive")
    parser.add_argument("--verify-release", metavar="VERSION",
                        help="Verify docs/results/vVERSION/recovery.json against that release's ZIP")
    args = parser.parse_args()
    if args.verify_release is not None:
        version = args.verify_release
        if args.publish or args.baseline or args.release:
            parser.error("--verify-release must be used alone")
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or version == BEFORE:
            parser.error("Expected a release version with recovery support, for example 2.0.2")
        source = RESULTS / ("v" + version) / "recovery.json"
        check(source.read_bytes(), version, load_fixtures())
        print(f"Verified v{version} ZIP identity, fixture digest, strict controls, recovery and five references")
        return
    if args.release and not args.baseline or args.publish and not (args.baseline and args.release):
        parser.error("--release needs --baseline and --publish needs both reports")
    cases = load_fixtures()
    before = (args.baseline or ARCHIVE / "v2.0.0.json").read_bytes()
    check(before, BEFORE, cases)
    print("Verified v2.0.0 package digest, fixture digest, strict controls and baseline outcomes")
    if args.baseline and not args.release:
        return
    after = (args.release or ARCHIVE / "v2.0.1.json").read_bytes()
    release = check(after, AFTER, cases)
    print("Verified v2.0.1 package digest, fixture digest, strict controls, recovery and five references")
    text = readme(cases, release).encode("utf-8")
    if args.publish:
        if ARCHIVE.exists() or ARCHIVE.is_symlink():
            raise ValueError("The archive already exists. Run without arguments to check it")
        # A private temporary directory carries its owner-only ACL through
        # a Windows rename. Stage beside the archive with normal inheritance.
        staging = RESULTS / (".recovery-" + uuid4().hex)
        staging.mkdir()
        (staging / "v2.0.0.json").write_bytes(before)
        (staging / "v2.0.1.json").write_bytes(after)
        (staging / "README.md").write_bytes(text)
        staging.rename(ARCHIVE)
        print("Created docs/results/recovery")
    elif not args.baseline:
        if (ARCHIVE / "README.md").read_text(encoding="utf-8") != text.decode("utf-8"):
            raise ValueError("The archived README differs from the checked evidence")
        print("Verified docs/results/recovery/README.md")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        sys.exit(f"Recovery archive check failed: {error}")
