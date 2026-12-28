"""Plan, check or run the frozen paired benchmark on a reserved physical Linux host."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from mcp_client import LIGHTPANDA, LP_SHA256
from run import sha
from workload import FROZEN_SHA256, workload_digest


def read_limits(membership, root):
    groups = [line[3:] for line in membership.splitlines() if line.startswith("0::/")]
    if len(groups) != 1 or ".." in groups[0].split("/") or not (root / "cgroup.controllers").is_file():
        raise ValueError("expected a unified cgroup v2 at /sys/fs/cgroup")
    group = root / groups[0].lstrip("/")
    limits = {}
    for name, count in (("cpu.max", 2), ("memory.max", 1)):
        fields = (group / name).read_text().split()
        if len(fields) != count or not all(x.isdecimal() and int(x) > 0 for x in fields):
            raise ValueError(f"expected a finite positive {name} in the current cgroup")
        limits[name] = " ".join(fields)
    return limits


def check_host():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("requires x86_64 Linux")
    if os.geteuid() == 0:
        raise ValueError("use an unprivileged account")
    probe = subprocess.run(["systemd-detect-virt"], text=True, capture_output=True, timeout=10)
    if probe.returncode != 1 or probe.stdout.strip() != "none" or probe.stderr.strip():
        raise ValueError("VM, container or inconclusive systemd-detect-virt result")
    if "hypervisor" in Path("/proc/cpuinfo").read_text().split():
        raise ValueError("CPU reports a hypervisor")
    limits = read_limits(Path("/proc/self/cgroup").read_text(), Path("/sys/fs/cgroup"))
    return dict(kernel=platform.release(), architecture=platform.machine(),
                virtualization=probe.stdout.strip(), limits=limits,
                affinity=sorted(os.sched_getaffinity(0)))


def check_binaries(paths):
    for path in paths.values():
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError(f"missing executable {path}")
    hashes = {name: sha(path) for name, path in paths.items()}
    if hashes["lightpanda"] != LP_SHA256:
        raise ValueError(f"expected official Lightpanda {LIGHTPANDA} x86_64 Linux release")
    return hashes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("plan", "check", "run"),
                        help="plan offline, check prerequisites without running browsers, or measure")
    parser.add_argument("--out", type=Path, default=Path("target/dedicated-linux"))
    parser.add_argument("--exclusive-host", action="store_true",
                        help="I have reserved this physical host exclusively for this measurement")
    args = parser.parse_args(argv)
    if args.mode == "run" and not args.exclusive_host:
        parser.error("run requires --exclusive-host after reserving the entire machine")

    out = args.out.resolve()
    paths = {"dashdom": ROOT / "target/release/dashdom", "lightpanda": ROOT / "target/lightpanda"}
    commands = {
        mode: [sys.executable, "-B", "benchmarks/run.py", mode,
               "--dashdom", str(paths["dashdom"]), "--lightpanda", str(paths["lightpanda"]),
               "--out", str(out / mode)]
        for mode in ("smoke", "compare")
    }
    if workload_digest() != FROZEN_SHA256:
        raise ValueError("generated tasks differ from the frozen v1 workload")
    manifest = dict(workload=FROZEN_SHA256, lightpanda=LIGHTPANDA, lightpanda_sha256=LP_SHA256,
                    cwd=str(ROOT), commands=commands)
    if args.mode != "plan":
        if out.exists():
            raise ValueError(f"choose an unused output directory with --out, found {out}")
        manifest.update(host=check_host(), binaries=check_binaries(paths))
    if args.mode != "run":
        print(json.dumps(dict(mode=args.mode, **manifest), indent=2))
        return 0

    out.mkdir(parents=True, exist_ok=False)
    manifest.update(exclusive_host_attested=True, started_utc=datetime.now(timezone.utc).isoformat())
    (out / "host.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for mode, command in commands.items():
        log = out / f"{mode}.log"
        print(f"Running {mode}, logging to {log}", flush=True)
        with log.open("xb") as stream:
            result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        if result.returncode:
            print(f"{mode} failed. Keep {out} for review.", file=sys.stderr)
            return result.returncode
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Dedicated benchmark stopped. {error}")
