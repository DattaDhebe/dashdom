"""Verify one 24-hour, 100-session report against the expected DashDOM executable."""
import argparse
from hashlib import file_digest
import json
import math
from pathlib import Path
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value, low, high):
    require(type(value) is int and low <= value <= high, "Invalid counter")
    return value


def release_means(memory, peak, rounds, *, hours=24):
    # Older v1 reports contain only the final release and the global peak.
    if hours == 24 and "release_hours" not in memory:
        return []
    buckets = memory.get("release_hours")
    require(isinstance(buckets, list) and len(buckets) == hours, "Missing hourly memory observations")
    total_count = 0
    means = []
    for hour, bucket in enumerate(buckets, 1):
        require(number(bucket["hour"], 1, hours) == hour, "Unordered memory observations")
        count = number(bucket["count"], 1, rounds)
        total_count += count
        low = number(bucket["minimum"], 1, peak)
        high = number(bucket["maximum"], low, peak)
        # Both extrema must be observed at least once.
        total = number(bucket["total"], low * (count - 1) + high, high * (count - 1) + low)
        means.append(round(total / count))
    require(total_count == rounds and low <= memory["last_release"] <= high,
            "Inconsistent release memory observations")
    return means


def verify(data, digest, max_mib, *, hours=24):
    require(hours in (24, 168), "Unsupported duration")
    seconds = hours * 3600
    require(data["schema"] == "dashdom-soak-v1" and data["origin"] == "loopback"
            and re.fullmatch("[0-9a-f]{64}", digest) and digest == data["executable_sha256"],
            "Expected one loopback trial with the specified executable digest")
    require(data["status"] == "passed" and data["phase"] == "complete" and data["clean_exit"] is True
            and "reason" not in data,
            "Trial has not completed successfully with a clean exit")
    require(data["requested_seconds"] == seconds and data["requested_rounds"] is None
            and data["sessions_per_worker"] == [25] * 4 and data["sessions"] == 100
            and data["peak_pending_initial_requests"] == data["peak_open_sessions"] == 100,
            f"Expected {hours} hours with 100 overlapping sessions on four workers")

    timeout = number(data["round_timeout_seconds"], 1, 30)
    spacing = number(data["interval_ms"], 100, 60000)
    elapsed = data["elapsed_seconds"]
    require(type(elapsed) in (float, int) and math.isfinite(elapsed) and elapsed >= seconds,
            "Short or invalid duration")
    rounds = number(data["rounds_passed"], 1, seconds * 10 + 2)
    active = number(data["active_ms"], 1, math.ceil(elapsed * 1000 + rounds / 2))
    gap = number(data["max_start_gap_ms"], 1, spacing + timeout * 1000)
    # Include one startup-to-first-round gap and the last round's deadline.
    # The driver rounds each gap up to the next millisecond.
    require((rounds - 2) * spacing <= elapsed * 1000 <= rounds * gap + timeout * 1000 + 1
            and active <= rounds * (timeout * 1000 + 1),
            "Duration inconsistent with spacing and round count")
    samples = 100 * rounds
    require(data["rounds_started"] == rounds and data["requests"] == 3 * samples
            and data["samples_started"] == data["samples_passed"] == samples
            and data["samples_failed"] == data["samples_incomplete"] == 0, "Missing session samples")
    require(data["checks"] == {phase: samples for phase in
            ("open", "interact", "revisit", "close", "reopen", "release")}, "Incomplete phase counts")
    last = data["last_samples"]
    require(isinstance(last, list) and len(last) == 100, "Incomplete last round")
    for slot, sample in enumerate(last):
        require(number(sample["slot"], 0, 99) == slot and sample["phase"] == "release"
                and sample["status"] == "passed" and "reason" not in sample,
                "Last round did not release every slot")
        number(sample["elapsed_ms"], 0, timeout * 1000)
    latencies = data["session_completion_ms"]
    p50, p95, p99 = (number(latencies[key], 0, timeout * 1000) for key in ("p50", "p95", "p99"))
    require(latencies["count"] == samples and p50 <= p95 <= p99, "Invalid latency summary")
    limit = number(data["rss_limit_mib"], 1, number(max_mib, 1, 65536))
    memory = data["sampled_worker_rss_bytes"]
    require(memory["samples"] == 1 + 2 * rounds and memory["unavailable"] == 0,
            "Missing memory observations")
    peak = number(memory["peak"], 1, limit * 2**20)
    for key in ("initial", "last_open", "last_release"):
        number(memory[key], 1, peak)
    return dict(sha256=digest, seconds=elapsed, active_ms=active, rounds=rounds, sessions_per_round=100,
                samples=samples, requests=data["requests"], peak_sampled_bytes=peak,
                hourly_mean_release_bytes=release_means(memory, peak, rounds, hours=hours),
                final_release_bytes=memory["last_release"], max_gap_ms=gap)


def unique(pairs):
    values = dict(pairs)
    require(len(values) == len(pairs), "Duplicate report key")
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    pin = parser.add_mutually_exclusive_group(required=True)
    pin.add_argument("--dashdom", type=Path, help="Hash this binary without executing it")
    pin.add_argument("--sha256", help="Expected executable digest recorded independently")
    parser.add_argument("--max-rss-mib", required=True, type=int)
    args = parser.parse_args()
    try:
        digest = args.sha256
        if args.dashdom:
            with args.dashdom.open("rb") as stream:
                digest = file_digest(stream, "sha256").hexdigest()
        with args.report.open("rb") as stream:
            body = stream.read(1_048_577)
        require(len(body) <= 1_048_576, "Report exceeds 1 MiB")
        report = json.loads(body, object_pairs_hook=unique)
        print(json.dumps(verify(report, digest, args.max_rss_mib), indent=2))
    except (ValueError, TypeError, KeyError, RecursionError, OSError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
