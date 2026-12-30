"""Plan, run or check one uninterrupted 168-hour DashDOM operations trial."""

import argparse
import asyncio
from datetime import datetime, timedelta
from hashlib import file_digest
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import soak
from check_endurance import number, require, unique, verify

HOURS = 168
SECONDS = HOURS * 3600
CADENCE_MS = 60_000
TIMEOUT = 30
MAX_GAP_MS = CADENCE_MS + TIMEOUT * 1000
MAX_BYTES = 256 * 1024


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("plan", "run", "check"):
        sub = commands.add_parser(action, allow_abbrev=False)
        sub.add_argument("--version", required=True, help="Expected MCP version, e.g. 1.9.0")
        sub.add_argument("--max-rss-mib", required=True, type=int)
        if action != "check":
            sub.add_argument("--dashdom", required=True, type=Path)
        if action != "plan":
            sub.add_argument("--sha256", required=True)
            sub.add_argument("--checkpoint", required=True, type=Path)
        if action == "run":
            sub.add_argument("--confirm-168-hours", required=True, action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[0-9]{1,8}\.[0-9]{1,8}\.[0-9]{1,8}(?:[-+][A-Za-z0-9_.+-]{1,48})?", args.version):
        parser.error("Expected a numeric MCP version with optional build suffix")
    if not 1 <= args.max_rss_mib <= 65536:
        parser.error("Expected an RSS budget between 1 and 65536 MiB")
    if args.command != "plan" and not re.fullmatch("[0-9a-f]{64}", args.sha256):
        parser.error("Expected a lowercase SHA-256 digest")
    return args


def plan(args):
    """Read only the executable bytes. The version is the operator's expectation."""
    with args.dashdom.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    return dict(status="planned", sha256=digest, required_version=args.version,
                max_rss_mib=args.max_rss_mib, sessions=100, sessions_per_worker=[25] * 4,
                requested_seconds=SECONDS, interval_ms=CADENCE_MS, round_timeout_seconds=TIMEOUT)


def driver(args):
    require(args.command == "run" and args.confirm_168_hours is True, "Explicit confirmation required")
    require(sys.platform in ("linux", "win32"), "Sampled memory requires Linux or Windows")
    return argparse.Namespace(dashdom=args.dashdom, checkpoint=args.checkpoint,
                              sessions=100, rounds=None, duration_seconds=SECONDS,
                              interval_ms=CADENCE_MS, timeout_seconds=TIMEOUT,
                              max_rss_mib=args.max_rss_mib)


def read(path):
    with path.open("rb") as stream:
        body = stream.read(MAX_BYTES + 1)
    require(len(body) <= MAX_BYTES, "Report exceeds 256 KiB")
    return json.loads(body, object_pairs_hook=unique)


def utc(value):
    stamp = datetime.fromisoformat(value)
    require(stamp.utcoffset() == timedelta(), "Expected UTC")
    return stamp


def check(data, args):
    require(data["schema"] == "dashdom-soak-v1" and data["origin"] == "loopback"
            and data["executable_sha256"] == args.sha256 and data["required_version"] == args.version
            and data["rss_limit_mib"] == args.max_rss_mib,
            "Unexpected version, executable or budget")
    require(data["requested_seconds"] == SECONDS and data["requested_rounds"] is None
            and data["sessions"] == 100 and data["sessions_per_worker"] == [25] * 4
            and data["interval_ms"] == CADENCE_MS and data["round_timeout_seconds"] == TIMEOUT,
            "Unexpected operations plan")
    started, updated = utc(data["started_utc"]), utc(data["checkpoint_utc"])
    if data["status"] in ("running", "interrupted", "failed"):
        # A hard stop cannot change the last atomic snapshot. Never infer
        # process liveness, clean shutdown or duration from its age.
        phases = (*soak.PHASES, "startup", "identity", "wall_clock", "completed_round", "shutdown")
        reasons = ("CancelledError", "TimeoutError", "ValueError", "MemoryError", "OSError", "unclean")
        state = "running_or_stopped" if data["status"] == "running" else data["status"]
        return dict(accepted=False, status=state, checkpoint_utc=updated.isoformat(),
                    phase=data["phase"] if data["phase"] in phases else "unknown",
                    reason=data.get("reason") if data.get("reason") in reasons else None,
                    rounds_passed=number(data["rounds_passed"], 0, 10081),
                    samples_failed=number(data["samples_failed"], 0, 100),
                    samples_incomplete=number(data["samples_incomplete"], 0, 100),
                    clean_exit=data.get("clean_exit") if type(data.get("clean_exit")) is bool else None)
    require(data["version"] == args.version and "fixture_errors" not in data,
            "Unexpected worker version or fixture errors")
    result = verify(data, args.sha256, args.max_rss_mib, hours=HOURS)
    elapsed = result["seconds"]
    wall = (updated - started).total_seconds()
    gap = number(data["max_wall_start_gap_ms"], 1, MAX_GAP_MS)
    require(wall >= SECONDS and elapsed <= SECONDS + 120 and abs(wall - elapsed) <= 90
            and wall <= result["rounds"] * gap / 1000 + 90,
            "Wall clock and monotonic timing disagree")
    # At most 60 starts per hour, plus the deadline round in the last
    # bucket. Even at the maximum gap, no hour can be nearly empty.
    for row in data["sampled_worker_rss_bytes"]["release_hours"]:
        number(row["count"], 39, 61 if row["hour"] == HOURS else 60)
    return dict(accepted=True, status="passed", version=args.version, max_wall_gap_ms=gap, **result)


def execute(args):
    if args.command == "plan":
        return plan(args)
    if args.command == "run":
        config = driver(args)
        asyncio.run(soak.main(config, required_identity=(args.version, args.sha256)))
    # Always verify the saved evidence, including immediately after a run.
    return check(read(args.checkpoint), args)


if __name__ == "__main__":
    args = options()
    try:
        result = execute(args)
    except (ValueError, TypeError, KeyError, OSError, OverflowError, RecursionError, KeyboardInterrupt):
        result = dict(accepted=False, status="rejected", operation=args.command)
    print(json.dumps(result, indent=2))
    sys.exit(int(result.get("accepted") is False))
