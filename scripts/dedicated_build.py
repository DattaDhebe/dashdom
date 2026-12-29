"""Record a locked Cargo build and bind its artifact to paired measurements."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import PurePosixPath
import platform
import re
import subprocess

from run import sha


BUILD = ["cargo", "build", "--locked", "--release", "--bin", "dashdom",
         "--target-dir", "target", "--message-format=json-render-diagnostics"]
EXECUTABLE = "target/release/dashdom"


def build_inputs(root):
    def command(*args):
        return subprocess.check_output(args, cwd=root, text=True, timeout=30).strip()

    if command("git", "status", "--porcelain", "--untracked-files=all", "--",
               "Cargo.toml", "Cargo.lock", "src", "build.rs", ".cargo"):
        raise ValueError("expected clean build inputs at the measured Git revision")
    sources = {file.relative_to(root).as_posix(): sha(file)
               for file in (root / "Cargo.toml", *(root / "src").rglob("*")) if file.is_file()}
    return dict(commit=command("git", "rev-parse", "HEAD"), cargo=command("cargo", "-V"),
                rustc=command("rustc", "-Vv"), cargo_lock=sha(root / "Cargo.lock"), sources=sources)


def validate_build(record, cwd, inputs, binary_sha256, start):
    """Check recorded facts against either the live checkout or a raw header."""
    try:
        root = PurePosixPath(cwd)
        artifact = record["artifact"]
        target, profile = artifact["target"], artifact["profile"]
        if (record["format"] != 1 or record["command"] != BUILD
                or artifact["reason"] != "compiler-artifact"
                or artifact["manifest_path"] != str(root / "Cargo.toml")
                or artifact["executable"] != str(root / EXECUTABLE)
                or target["src_path"] != str(root / "src/main.rs")
                or target["name"] != "dashdom" or target["kind"] != ["bin"]
                or type(artifact["fresh"]) is not bool or profile["test"] is not False
                or profile["debug_assertions"] is not False or profile["opt_level"] not in ("1", "2", "3", "s", "z")):
            raise ValueError("unexpected Cargo command, profile or DashDOM artifact")
        if (not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", record["commit"])
                or not record["cargo"].startswith("cargo ") or not record["rustc"].startswith("rustc ")
                or any(record[k] != inputs[k] for k in ("commit", "rustc", "cargo_lock", "sources"))
                or ("cargo" in inputs and inputs["cargo"] != record["cargo"])):
            raise ValueError("build sources or toolchain differ from the measured checkout")
        if record["sha256"] != binary_sha256:
            raise ValueError("DashDOM executable differs from recorded Cargo artifact")
        finished = datetime.fromisoformat(record["finished_utc"])
        if finished.utcoffset() != timedelta(0) or finished > start:
            raise ValueError("build did not precede the measurement")
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError("invalid dedicated build record") from exc


def build(root, output):
    if platform.system() != "Linux" or platform.machine() != "x86_64" or os.geteuid() == 0:
        raise ValueError("build requires an unprivileged x86_64 Linux user")
    if output.exists():
        raise ValueError("choose a fresh --build-record path")
    inputs = build_inputs(root)
    # Cargo sends diagnostics to stderr. Only the binary artifact is retained.
    result = subprocess.run(BUILD, cwd=root, stdout=subprocess.PIPE, text=True, check=True)
    messages = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    artifacts = [m for m in messages if m.get("reason") == "compiler-artifact"
                 and m.get("target", {}).get("name") == "dashdom" and m.get("executable")]
    if (len(artifacts) != 1 or messages[-1].get("reason") != "build-finished"
            or messages[-1].get("success") is not True):
        raise ValueError("expected exactly one completed DashDOM binary build")
    if inputs != build_inputs(root):
        raise ValueError("checkout or toolchain changed during compilation")
    executable = root / EXECUTABLE
    if executable.is_symlink() or not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError("expected an executable release artifact")
    digest = sha(executable)
    now = datetime.now(timezone.utc)
    record = dict(format=1, command=BUILD, artifact=artifacts[0], sha256=digest,
                  finished_utc=now.isoformat(), **inputs)
    validate_build(record, root.as_posix(), inputs, digest, now)
    with output.open("x", encoding="utf-8") as target:
        json.dump(record, target, indent=2)
        target.write("\n")
    return digest
