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


def counts(data, expected, message):
    # JSON false and 0.0 compare equal to 0 in Python. Require actual counters.
    require(isinstance(data, dict)
            and all(type(data.get(key)) is int and data[key] == value for key, value in expected.items()), message)


def release_means(memory, peak, rounds, gap, timeout, *, hours=24):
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
        # Even allowing a gap across the hour boundary and a full round of
        # timing slack, these starts must account for an entire hour.
        require((count + 1) * gap + timeout * 1000 >= 3_600_000,
                "Too few release observations for the measured start gap")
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
            and not {"reason", "failed_phase_ms", "fixture_errors"}.intersection(data),
            "Trial has not completed successfully with a clean exit")
    plan = f"Expected {hours} hours with 100 overlapping sessions on four workers"
    counts(data, dict(requested_seconds=seconds, sessions=100, peak_pending_initial_requests=100,
                      peak_open_sessions=100), plan)
    require(data["requested_rounds"] is None and data["sessions_per_worker"] == [25] * 4
            and all(type(n) is int for n in data["sessions_per_worker"]), plan)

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
            and elapsed * 1000 <= (seconds + timeout) * 1000 + gap + 1
            and active <= rounds * (timeout * 1000 + 1),
            "Duration inconsistent with spacing and round count")
    samples = 100 * rounds
    counts(data, dict(rounds_started=rounds, requests=3 * samples, samples_started=samples,
                      samples_passed=samples, samples_failed=0, samples_incomplete=0), "Missing session samples")
    phases = ("open", "interact", "revisit", "close", "reopen", "release")
    require(isinstance(data["checks"], dict) and set(data["checks"]) == set(phases), "Unexpected phases")
    counts(data["checks"], dict.fromkeys(phases, samples), "Incomplete phase counts")
    last = data["last_samples"]
    require(isinstance(last, list) and len(last) == 100, "Incomplete last round")
    for slot, sample in enumerate(last):
        require(isinstance(sample, dict) and set(sample) == {"slot", "phase", "status", "elapsed_ms"}
                and number(sample["slot"], 0, 99) == slot and sample["phase"] == "release"
                and sample["status"] == "passed",
                "Last round did not release every slot")
        number(sample["elapsed_ms"], 1, min(timeout * 1000, active + 1))
    latencies = data["session_completion_ms"]
    counts(latencies, dict(count=samples), "Missing latency samples")
    minimum = 1
    for rank in (50, 95, 99):
        minimum = number(latencies[f"p{rank}"], minimum, timeout * 1000)
        # At most 100 slots per round can contribute to the tail at or
        # above a nearest-rank percentile. Slot times round up, round
        # times round to nearest, so allow a millisecond per round.
        tail_rounds = (rounds * (100 - rank)) // 100 + 1
        require(active >= tail_rounds * (minimum - 1), "Latency exceeds recorded active time")
    limit = number(data["rss_limit_mib"], 1, number(max_mib, 1, 65536))
    memory = data["sampled_worker_rss_bytes"]
    counts(memory, dict(samples=1 + 2 * rounds, unavailable=0), "Missing memory observations")
    peak = number(memory["peak"], 1, limit * 2**20)
    for key in ("initial", "last_open", "last_release"):
        number(memory[key], 1, peak)
    return dict(sha256=digest, seconds=elapsed, active_ms=active, rounds=rounds, sessions_per_round=100,
                samples=samples, requests=data["requests"], peak_sampled_bytes=peak,
                hourly_mean_release_bytes=release_means(memory, peak, rounds, gap, timeout, hours=hours),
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
