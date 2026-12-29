"""Run from the pinned DashDOM checkout. The workflow supplies the systemd scope."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path.cwd() / "scripts"))
import dedicated_linux


def check_limits(host):
    quota, period = map(int, host["limits"]["cpu.max"].split())
    if quota != 2 * period or int(host["limits"]["memory.max"]) != 2**31:
        raise ValueError("expected CPUQuota=200% and MemoryMax=2G in the measurement scope")
    if "9950X" not in (host["cpu"] or ""):
        raise ValueError("expected the CodSpeed Ryzen 9950X runner")


def probe():
    host = dedicated_linux.check_host()
    governor = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    host.update(governor=governor.read_text().strip() if governor.is_file() else None,
                utc=datetime.now(timezone.utc).isoformat(),
                revision=os.environ["DASHDOM_REV"],
                job=f'{os.environ["GITHUB_SERVER_URL"]}/{os.environ["GITHUB_REPOSITORY"]}'
                    f'/actions/runs/{os.environ["GITHUB_RUN_ID"]}/attempts/{os.environ["GITHUB_RUN_ATTEMPT"]}')
    print(json.dumps(host, indent=2), flush=True)
    check_limits(host)


def replay():
    # Pin the digest printed at measurement time, never one regenerated from the bundle.
    log = Path("target/paired.log").read_text(encoding="utf-8")
    digests = re.findall(r"^Evidence index SHA-256  ([0-9a-f]{64})$", log, re.MULTILINE)
    if len(digests) != 1:
        raise ValueError("expected exactly one completed comparison with an evidence index")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(f'DashDOM `{os.environ["DASHDOM_REV"]}`\n\nEvidence SHA-256 `{digests[0]}`', file=summary)
    return dedicated_linux.main(["verify", "--require-build", "--index-sha256", digests[0]])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("probe", "compare-exclusive", "verify"))
    mode = parser.parse_args(argv).mode
    if mode == "verify":
        return replay()
    probe()
    if mode == "probe":
        return 0
    record = ["--build-record", "target/dedicated-build.json"]
    status = dedicated_linux.main(["check", *record])
    if status:
        return status
    return dedicated_linux.main(["run", "--exclusive-host", *record])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(f"Dedicated benchmark stopped. {error}")
