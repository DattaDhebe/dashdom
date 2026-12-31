"""Synthetic verification only, plus optional single-round loopback checks."""

import argparse
import asyncio
import contextlib
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seven_day as week
import soak
import test_soak

IDENTITY = ["--version", "1.9.0", "--max-rss-mib", "512"]
CHECK = ["--sha256", "a" * 64, "--checkpoint", "unused", *IDENTITY]
ARGS = week.options(["check", *CHECK])


def synthetic():
    """Adapt the existing simulated 24-hour counters. No timing evidence."""
    report = test_soak.EnduranceChecks().report()
    rounds = 10081
    n = 100 * rounds
    report.update(started_utc="2026-01-01T00:00:00+00:00", checkpoint_utc="2026-01-08T00:00:02+00:00",
                  version="1.9.0", required_version="1.9.0", max_wall_start_gap_ms=60020,
                  requested_seconds=604800, elapsed_seconds=604802, active_ms=rounds * 1000,
                  rounds_passed=rounds, rounds_started=rounds, samples_started=n,
                  samples_passed=n, requests=3 * n, checks=dict.fromkeys(soak.PHASES, n))
    report["session_completion_ms"]["count"] = n
    memory = report["sampled_worker_rss_bytes"]
    memory["samples"] = 1 + 2 * rounds
    for i in range(rounds):
        soak.record_release(memory, i * 60, 200, hours=168)
    return report


class Checks(unittest.TestCase):
    def test_plan_never_launches_and_run_needs_explicit_consent(self):
        with tempfile.TemporaryDirectory() as root:
            binary = Path(root) / "fake"
            binary.write_bytes(b"fake")
            args = week.options(["plan", "--dashdom", str(binary), *IDENTITY])
            with patch.object(soak, "main") as launch:
                plan = week.execute(args)
                launch.assert_not_called()
            self.assertEqual(plan["sha256"], sha256(b"fake").hexdigest())
            self.assertEqual(plan["requested_seconds"], 604800)
            self.assertEqual(list(Path(root).iterdir()), [binary])
        base = ["run", "--dashdom", "unused", *CHECK]
        for flags in ([], ["--confirm"], ["--confirm-168-hours", "--interval-ms", "1"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                week.options(base + flags)
        with patch.object(sys, "platform", "linux"):
            config = week.driver(week.options(base + ["--confirm-168-hours"]))
        self.assertEqual((config.sessions, config.duration_seconds, config.interval_ms, config.timeout_seconds),
                         (100, 604800, 60000, 30))

    def test_week_has_distinct_hourly_buckets_and_cannot_pass_as_one_day(self):
        data = synthetic()
        result = week.check(data, ARGS)
        self.assertTrue(result["accepted"])
        self.assertEqual(result["samples"], 1008100)
        self.assertEqual(result["hourly_mean_release_bytes"], [200] * 168)
        buckets = data["sampled_worker_rss_bytes"]["release_hours"]
        self.assertEqual([b["count"] for b in buckets], [60] * 167 + [61])
        self.assertLess(len(json.dumps(data, indent=2)), week.MAX_BYTES)
        with self.assertRaises(ValueError):
            week.verify(data, ARGS.sha256, 512)
        for remove in (lambda: buckets.pop(), lambda: data["sampled_worker_rss_bytes"].pop("release_hours")):
            remove()
            with self.assertRaises(ValueError):
                week.check(data, ARGS)

    def test_rejects_wrong_build_missing_checks_and_clock_gaps(self):
        data = synthetic()
        for key, value in [("version", "1.8.0"), ("required_version", "1.8.0"),
                           ("executable_sha256", "b" * 64), ("rss_limit_mib", 128),
                           ("requested_seconds", 86400), ("elapsed_seconds", 604799.9),
                           ("checkpoint_utc", "2026-01-07T23:59:59+00:00"),
                           ("checkpoint_utc", "2026-01-09T00:00:00+00:00"),
                           ("max_wall_start_gap_ms", 90001), ("max_start_gap_ms", 90001),
                           ("failed_phase_ms", 42), ("samples_failed", False), ("active_ms", 1),
                           ("interval_ms", 59999), ("samples_passed", 1008099), ("requests", 3024299),
                           ("checks", {}), ("fixture_errors", {"barrier": 1}), ("clean_exit", False)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                week.check(dict(data, **{key: value}), ARGS)

    def test_aggregate_totals_cannot_hide_a_sparse_hour(self):
        data = synthetic()
        # The first hour has 40 starts with a reported maximum gap of
        # 60.2 seconds. All aggregate counts and per-hour extrema agree.
        rounds = data["rounds_started"] - 20
        n = 100 * rounds
        data.update(rounds_started=rounds, rounds_passed=rounds, samples_started=n,
                    samples_passed=n, requests=3 * n, checks=dict.fromkeys(soak.PHASES, n),
                    max_start_gap_ms=60200, max_wall_start_gap_ms=60200)
        data["session_completion_ms"]["count"] = n
        memory = data["sampled_worker_rss_bytes"]
        memory["samples"] = 1 + 2 * rounds
        memory["release_hours"][0].update(count=40, total=40 * 200)
        with self.assertRaisesRegex(ValueError, "Too few release observations"):
            week.check(data, ARGS)

    def test_wall_clock_rejects_sleep_and_backward_steps(self):
        data = synthetic()
        soak.wall_gap(data, 10, 100)
        for later in [9, 100.001]:
            with self.assertRaises(TimeoutError):
                soak.wall_gap(data, 10, later)
            self.assertEqual(data["phase"], "wall_clock")

    def test_interruption_is_diagnostic_only(self):
        data = synthetic()
        for state in ("running", "interrupted", "failed"):
            report = dict(data, status=state, phase="interact", reason="private", samples_incomplete=100)
            result = week.check(report, ARGS)
            self.assertFalse(result["accepted"])
            self.assertEqual(result["samples_incomplete"], 100)
            self.assertEqual(result["phase"], "interact")
            self.assertNotIn("private", json.dumps(result))

    def test_rejects_oversized_and_duplicate_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status"
            for data in (b" " * (week.MAX_BYTES + 1), b'{"status":1,"status":2}'):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    week.read(path)


class IdentityChecks(unittest.IsolatedAsyncioTestCase):
    binary = version = None

    async def test_wrong_digest_fails_before_launch(self):
        args = soak.options(["--dashdom", __file__])
        with patch.object(asyncio, "create_subprocess_exec") as spawn, self.assertRaises(ValueError):
            await soak.run(args, required_identity=("1.9.0", ARGS.sha256))
        spawn.assert_not_called()

    async def test_one_round_with_pins_and_no_credit_for_short_trials(self):
        if not self.binary:
            self.skipTest("pass --dashdom and --version for a two-session local smoke")
        digest = sha256(self.binary.read_bytes()).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            for name, version in (("good", self.version), ("wrong", self.version + "-unexpected")):
                path = Path(tmp) / name
                args = soak.options(["--dashdom", str(self.binary), "--checkpoint", str(path)])
                result = await soak.run(args, required_identity=(version, digest))
                self.assertEqual(week.read(path), result)
                self.assertTrue(result["clean_exit"])
                if name == "good":
                    self.assertEqual((result["status"], result["requests"]), ("passed", 6))
                else:
                    self.assertEqual((result["phase"], result["requests"]), ("identity", 0))
                with self.assertRaises(ValueError):
                    week.check(result, argparse.Namespace(sha256=digest, version=version, max_rss_mib=None))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    parser.add_argument("--version")
    config, rest = parser.parse_known_args()
    if bool(config.dashdom) != bool(config.version):
        parser.error("supply both --dashdom and --version")
    IdentityChecks.binary, IdentityChecks.version = config.dashdom, config.version
    unittest.main(argv=[sys.argv[0], *rest])
