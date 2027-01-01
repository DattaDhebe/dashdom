"""Build and exercise a local, platform-specific DashDOM bridge archive.

Run from the source checkout used for the worker. The test runs the *extracted*
Python and Node clients from a new directory using only the pinned dependencies.
The archive is development-only and never uploaded.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CDP = ROOT / "integrations/cdp"
WORKER = "dashdom.exe" if os.name == "nt" else "dashdom"
TEST = "integrations/cdp/test_shadow.py"


def files(worker, notices):
    yield WORKER, worker
    yield "LICENSE", ROOT / "LICENSE"
    yield "THIRD-PARTY-NOTICES.txt", notices
    yield "integrations/clients/dashdom.py", ROOT / "integrations/clients/dashdom.py"
    for name in ("container_guard", "isolated_worker", "linux_sandbox", "macos_limits",
                 "origins", "windows_job", "worker_budget"):
        source = ROOT / "integrations/isolation" / (name + ".py")
        yield source.relative_to(ROOT).as_posix(), source
    for source in sorted(CDP.glob("*.py")):
        if not source.name.startswith("test_"):
            yield source.relative_to(ROOT).as_posix(), source
    for name in ("PLAYWRIGHT.md", "SELECTORS.md", "test_shadow.py", "matrix/elements.py",
                 "matrix/run.py", "matrix/validate.py", "matrix/shadow.html", "matrix/shadow.py",
                 "matrix/launch.mjs", "matrix/shadow.mjs"):
        yield "integrations/cdp/" + name, CDP / name


def sha(data):
    return hashlib.sha256(data).hexdigest()


def package(worker, notices, out, dependencies=None):
    worker = worker.resolve(strict=True)
    if not notices.read_bytes().strip():
        raise ValueError("Supply worker notices for this platform")
    version = subprocess.check_output([str(worker), "--version"], text=True, timeout=10).strip()
    if not version.startswith("dashdom ") or version != "dashdom " + json.loads(
            (ROOT / "server.json").read_bytes())["version"]:
        raise ValueError("Worker version differs from this checkout")
    out.mkdir(exist_ok=False, parents=True)
    with TemporaryDirectory(dir=out) as folder:
        base = Path(folder).resolve()
        for name, source in files(worker, notices):
            dest = base / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(source.read_bytes())
        requirements = (CDP / "requirements.txt").read_text(encoding="utf8").strip()
        (base / "requirements.txt").write_text(requirements + "\nplaywright==1.66.1\n", encoding="utf8")
        (base / "README.txt").write_text(
            f"Development build of {version}, for this platform only. Python 3.11+.\n"
            "python -m pip install -r requirements.txt\n"
            f"python -B {TEST} --dashdom ./{WORKER}\n"
            f"python -B integrations/cdp/playwright_bridge.py --dashdom ./{WORKER}\n"
            "Keep the loopback address private. Use only trusted test pages.\n", encoding="utf8")
        hashes = {p.relative_to(base).as_posix(): sha(p.read_bytes())
                  for p in sorted(base.rglob("*")) if p.is_file()}
        (base / "manifest.json").write_text(json.dumps(hashes, indent=2) + "\n", encoding="ascii")
        bundle = out / "dashdom-playwright.zip"
        with zipfile.ZipFile(bundle, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in [*hashes, "manifest.json"]:
                archive.write(base / name, name)
    # Open only the archive just created from this checkout, never a supplied ZIP.
    with TemporaryDirectory() as folder:
        consumer = Path(folder)
        with zipfile.ZipFile(bundle) as archive:
            archive.extractall(consumer)
        if hashes != {name: sha((consumer / name).read_bytes()) for name in hashes}:
            raise ValueError("Archive payload mismatch")
        (consumer / WORKER).chmod(0o755)
        # An embeddable Windows interpreter can use a fresh --target installation.
        args = [sys.executable, "-I", "-B"]
        if dependencies:
            args += ["-c", "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));"
                     "sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name='__main__')",
                     str(dependencies.resolve(strict=True))]
        raw = subprocess.check_output([*args, TEST, "--dashdom", "./" + WORKER],
                                      cwd=consumer, timeout=180)
        report = json.loads(raw)
        if (report["binary_sha256"] != hashes[WORKER] or report["playwright"] != "1.66.1"
                or report["passed_in_both"] != report["defined"] or report["defined"] != 20):
            raise ValueError("Extracted bridge does not match worker or checks")
    (out / "consumer.json").write_bytes(raw)
    (out / "SHA256SUMS").write_text(f"{sha(bundle.read_bytes())}  {bundle.name}\n", encoding="ascii")
    print(f"{version}, Playwright {report['playwright']}, {report['passed_in_both']} paired checks passed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--worker", type=Path, required=True)
    cli.add_argument("--notices", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--dependencies", type=Path)
    package(**vars(cli.parse_args()))
