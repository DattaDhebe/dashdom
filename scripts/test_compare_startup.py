"""Offline tests for paired startup measurements. No worker, sockets or psutil required."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_startup as startup


def fixture(smoke=False):
    """Two synthetic pairs. The candidate takes half as long in each open phase."""
    hashes = {"baseline": "a" * 64, "candidate": ("a" if smoke else "b") * 64}
    rows = [dict(schema=startup.SCHEMA, mode="smoke" if smoke else "paired", pairs=2, hashes=hashes,
                 sources=startup.sources(), system="Windows", architecture="AMD64",
                 python="3.11.0", psutil="7.2.2", started_utc="2026-01-01T00:00:00+00:00")]
    for worker, (side, ms) in enumerate([("baseline", 20), ("candidate", 10),
                                         ("candidate", 15), ("baseline", 30)], 1):
        rows.append(dict(pair=(worker + 1) // 2, side=side, executable_sha256=hashes[side], version="2.0.1",
                         started_utc=f"2026-01-01T00:00:0{worker}+00:00",
                         status="passed", phase="complete", origin="loopback", clean_exit=True, processes=1,
                         sessions=10, peak_pending_initial_requests=10, requests=30, verified_requests=30,
                         checks=dict.fromkeys(startup.sessions.PHASES, 10), launch_to_dispatch_ns=3_000_000,
                         dispatch_to_barrier_ns=5_000_000, checks_ns=80_000_000,
                         verified_open_ns=[ms * i * 100_000 for i in range(1, 11)],
                         at_barrier=dict(user_ns=1_000_000, kernel_ns=0, private_bytes=9 << 20),
                         after_open=dict(user_ns=1_000_000, kernel_ns=0, private_bytes=8 << 20)))
    rows.append(dict(workers=4, finished_utc="2026-01-01T00:00:05+00:00"))
    return rows


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.raw = self.root / startup.RAW
        self.report = self.root / startup.REPORT
        self.enterContext(patch.object(startup.sessions, "Worker", side_effect=AssertionError("No worker")))
        self.enterContext(patch.object(startup, "LoopbackSite", side_effect=AssertionError("No server")))
        self.enterContext(patch.dict(sys.modules, {"psutil": None}))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("TOKIO_WORKER_THREADS", None)

    def store(self, records):
        self.raw.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in records))

    def reject(self, *args):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            startup.main(list(map(str, args)))
        self.assertEqual(error.exception.code, 2)

    def test_barrier_clock_and_last_verified_open(self):
        row = {}
        proc = SimpleNamespace(cpu_times=lambda: SimpleNamespace(user=.001, system=.002),
                               memory_info=lambda: SimpleNamespace(private=1234))
        checks = startup.OpenChecks(proc, row)
        checks.dispatch = 100
        with patch.object(startup, "perf_counter_ns", side_effect=range(110, 121)):
            checks.release()
            for _ in range(9):
                checks["open"] += 1
            self.assertNotIn("after_open", row)
            checks["open"] += 1
            checks["interact"] += 1
        self.assertEqual(row["verified_open_ns"], list(range(1, 11)))
        self.assertEqual(row["dispatch_to_barrier_ns"], 10)
        self.assertEqual(row["after_open"], dict(user_ns=1_000_000, kernel_ns=2_000_000, private_bytes=1234))

    def test_dense_open_has_guarded_markup_and_preserves_followup_pages(self):
        # Exercise the actual parent fixture without binding an HTTP server.
        site = object.__new__(startup.DenseSite)
        site.lock, site.barrier = Lock(), Barrier(1)
        site.pending = site.peak = site.requests = 0
        site.seen = set()
        for name in startup.sessions.SESSIONS:
            cookie, html = site.fixture(f"/open/{name}", "")
            self.assertEqual(cookie, f"owner={name}; Path=/")
            tiles, rest = html.split("<button")
            self.assertEqual(tiles.strip(), "".join(
                f'<div class="tile" data-index="{i}"><span></span></div>' for i in range(1000)))
            guard = rest.index('document.querySelectorAll("div.tile > span").length !== 1000')
            failure = rest.index('throw new Error', guard)
            for effect in ("localStorage.setItem", "sessionStorage.setItem", "history.replaceState", ".onclick"):
                self.assertLess(failure, rest.index(effect))
            for phase, expected in (("revisit", f"owner={name}"), ("reopen", "")):
                header, page = site.fixture(f"/{phase}/{name}", expected)
                self.assertEqual(header, "")
                self.assertNotIn("tile", page)
                self.assertIn(startup.sessions.STATE, page)
        self.assertEqual(len(site.seen), 30)
        self.assertIsNone(site.fixture("/open/tab-00", ""))
        self.assertIsNone(site.fixture("/open/unknown", ""))

    def test_dense_replay_requires_explicit_workload_and_current_source_pins(self):
        rows = fixture(smoke=True)
        self.store(rows)
        with self.assertRaisesRegex(ValueError, "Wrong startup workload"):
            startup.replay(self.root, dense=True)
        rows[0]["schema"] = startup.DENSE_SCHEMA
        self.store(rows)
        summary = startup.replay(self.root, dense=True)
        self.report.write_text(json.dumps(summary), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Wrong startup workload"):
            startup.check_saved(self.root)
        self.reject("--replay", self.root)
        with redirect_stdout(StringIO()) as output, patch.dict(os.environ, {"TOKIO_WORKER_THREADS": "4"}):
            startup.main(["--dense", "--replay", str(self.root)])
        self.assertIn("Dense workload", output.getvalue())
        rows[0]["sources"]["scripts/compare_startup.py"] = "a" * 64
        self.store(rows)
        with self.assertRaisesRegex(ValueError, "Changed harness"):
            startup.replay(self.root, dense=True)

    def test_no_inherited_worker_override_during_recording(self):
        folder = self.root / "new"
        for dense in (True, False):
            for value in ("", "2", "8"):
                with (self.subTest(dense=dense, value=value),
                      patch.object(startup.sys, "platform", "win32"),
                      patch.dict(os.environ, {"TOKIO_WORKER_THREADS": value}),
                      self.assertRaisesRegex(ValueError, "Unset TOKIO_WORKER_THREADS")):
                    startup.collect(folder, {}, 2, True, None, dense=dense)
        self.assertFalse(folder.exists())

    def test_paired_units_interval_and_order(self):
        rows = fixture()
        self.store(rows)
        summary = startup.replay(self.root, rows[0]["hashes"])
        self.assertEqual(summary["per_build"], dict(workers=2, completed_checks=120, verified_requests=60))
        self.assertEqual(summary["raw_sha256"], startup.digest(self.raw))
        metrics = summary["metrics"]
        opening = metrics["open_ms"]
        self.assertEqual((opening["baseline_median"], opening["candidate_median"]), (25, 12.5))
        self.assertEqual((opening["candidate_lower"], opening["median_saved"]), (2, 12.5))
        self.assertEqual(opening["bootstrap_95_saved"], [10, 15])
        self.assertEqual(opening["bootstrap_95_speedup"], [2, 2])
        for key in ("median_speedup", "baseline_first_speedup", "candidate_first_speedup"):
            self.assertEqual(opening[key], 2)
        for key, value in (("batch_ms", 30), ("launch_to_open_ms", 33), ("open_cpu_ms", 0),
                           ("cpu_to_open_ms", 1), ("private_at_open_mib", 8),
                           ("private_change_mib", -1), ("all_checks_ms", 80)):
            self.assertEqual(metrics[key]["baseline_median"], value)
        self.assertNotIn("median_speedup", metrics["open_cpu_ms"])

    def test_offline_cli_replay_and_exact_report_check(self):
        self.store(fixture(smoke=True))
        summary = startup.replay(self.root)
        self.assertNotIn("bootstrap_95_speedup", summary["metrics"]["open_ms"])
        self.report.write_text(json.dumps(summary), encoding="utf-8")
        with redirect_stdout(StringIO()) as output:
            startup.main(["--replay", str(self.root), "--baseline-sha256", "a" * 64, "--candidate-sha256", "a" * 64])
        self.assertIn("Smoke validation only", output.getvalue())
        for key, value in (("status", "failed"), ("raw_sha256", "0" * 64), ("per_build", {}), ("metrics", {})):
            self.report.write_text(json.dumps({**summary, key: value}), encoding="utf-8")
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "differs"):
                startup.check_saved(self.root)
        summary["metrics"]["open_cpu_ms"]["baseline_median"] = False
        self.report.write_text(json.dumps(summary), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differs"):
            startup.check_saved(self.root)

    def test_archived_sources_require_the_exact_original_recording(self):
        for tag in ("v2.0.2", "v2.1.0"):
            raw = startup.ROOT / "docs/results" / tag / "startup" / startup.RAW
            with self.subTest(tag=tag):
                self.assertIn(startup.digest(raw), startup.ARCHIVED_RECORDINGS)
                # Re-encoding an unchanged row preserves all counters and the
                # historical source hashes, but produces a different file.
                self.raw.write_bytes(raw.read_bytes().replace(b'":', b'": ', 1))
                with self.assertRaisesRegex(ValueError, "Changed harness"):
                    startup.replay(self.root)

    def test_order_identity_and_completion(self):
        base = fixture()
        self.store(base)
        with self.assertRaisesRegex(ValueError, "pins"):
            startup.replay(self.root, {"baseline": "b" * 64, "candidate": "a" * 64})
        for record, key, value in [
            (0, "hashes", dict.fromkeys(startup.SIDES, "f" * 64)), (0, "mode", "unknown"),
            (0, "pairs", 3), (0, "sources", {}), (0, "started_utc", "2026-01-01"),
            (1, "side", "candidate"), (1, "pair", True), (1, "executable_sha256", "b" * 64),
            (2, "started_utc", base[0]["started_utc"]), (3, "side", "baseline"),
            (4, "version", "2.0.0"), (-1, "workers", 3), (-1, "finished_utc", base[1]["started_utc"]),
        ]:
            with self.subTest(key=key, record=record):
                rows = deepcopy(base)
                rows[record][key] = value
                self.store(rows)
                with self.assertRaises(ValueError):
                    startup.replay(self.root)
        for rows in (base[:2], base[:-1], [*base, base[-1]]):
            self.store(rows)
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                startup.replay(self.root)

    def test_session_coverage_and_resource_guards(self):
        row = fixture()[1]
        for key, value in [
            ("phase", "open"), ("status", "failed"), ("clean_exit", 1), ("processes", True),
            ("origin", "public"), ("peak_pending_initial_requests", 9), ("requests", 31),
            ("verified_requests", 29), ("checks", {**row["checks"], "release": 9}),
            ("checks", {**row["checks"], "revisit": 10.0}), ("verified_open_ns", [1] * 9),
            ("verified_open_ns", row["verified_open_ns"][::-1]), ("checks_ns", 25_000_000),
            ("dispatch_to_barrier_ns", -1), ("launch_to_dispatch_ns", 0),
            ("after_open", dict(row["after_open"], private_bytes=0)),
            ("at_barrier", dict(row["at_barrier"], kernel_ns=1)),
            ("after_open", dict(row["after_open"], kernel_ns=True)),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                startup.observations({**row, key: value})

    def test_duplicate_keys_and_bounded_inputs(self):
        self.store(fixture(smoke=True))
        self.raw.write_bytes(b'{"pairs":2,' + self.raw.read_bytes()[1:])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            startup.replay(self.root)
        self.raw.write_bytes(b"x" * (startup.MAX_LINE + 1) + b"\n{}\n")
        with self.assertRaisesRegex(ValueError, "size"):
            startup.replay(self.root)
        self.store(fixture(smoke=True))
        self.report.write_bytes(b"x" * (1 + (1 << 20)))
        with self.assertRaisesRegex(ValueError, "oversized"):
            startup.check_saved(self.root)

    def test_fresh_output_and_order_with_an_offline_recorder(self):
        self.check_recorder(dense=False)

    def test_dense_recording_tags_all_workers_and_output(self):
        self.check_recorder(dense=True)

    def check_recorder(self, *, dense):
        rows = fixture(smoke=True)
        begin, end = (rows[0]["started_utc"], rows[-1]["finished_utc"])
        times = iter([begin, end])

        class Clock(startup.datetime):
            @classmethod
            def now(cls, tz):
                return cls.fromisoformat(next(times))

        files = [self.root / f"{side}.exe" for side in startup.SIDES]
        for file in files:
            file.write_bytes(b"MZfixture")
        digest = startup.digest(files[0])
        samples = []
        for row in rows[1:-1]:
            sample = {k: v for k, v in row.items() if k not in ("pair", "side")}
            sample["executable_sha256"] = digest
            samples.append(sample)
        folder = self.root / "caller" / "chosen"
        # The recorder resolves aliases such as /var on macOS and short
        # Windows TEMP names. Exercise normalization on every host.
        alias = self.root / "alias"
        alias.mkdir()
        before = alias / ".." / files[0].name
        args = ["--baseline", str(before), "--candidate", str(files[1]), "--out", str(folder),
                "--smoke", "--baseline-sha256", digest, "--candidate-sha256", digest]
        if dense:
            args.append("--dense")
        with (patch.object(startup, "run", side_effect=samples) as record,
              patch.object(startup, "datetime", Clock),
              patch.object(startup.sys, "platform", "win32"),
              patch.object(startup.platform, "system", return_value="Windows"),
              patch.object(startup.platform, "machine", return_value="AMD64"),
              patch.dict(sys.modules, {"psutil": SimpleNamespace(__version__="7.2.2")}),
              redirect_stdout(StringIO()), redirect_stderr(StringIO())):
            startup.main(args)
            expected = [path.resolve(strict=True) for path in files]
            self.assertEqual([call.args[0] for call in record.call_args_list], expected + expected[::-1])
            self.assertEqual([call.kwargs["dense"] for call in record.call_args_list], [dense] * 4)
        self.assertEqual({p.name for p in folder.iterdir()}, {startup.REPORT, startup.RAW})
        self.reject(*args)
        summary = startup.check_saved(folder, dense=dense)
        self.assertEqual(summary["per_build"]["completed_checks"], 120)
        self.assertEqual(summary["run"]["schema"], startup.DENSE_SCHEMA if dense else startup.SCHEMA)

    def test_invalid_cli_and_binary_inputs_never_start_a_worker(self):
        exe = self.root / "test.exe"
        exe.write_bytes(b"MZfixture")
        other = self.root / "other.exe"
        other.write_bytes(b"bad")
        destination = self.root / "new"
        args = ("--out", destination, "--baseline", exe, "--candidate", exe)
        with patch.object(startup.sys, "platform", "win32"):
            self.reject(*args)
            self.reject(*args, "--pairs", "3")
            self.reject(*args, "--baseline-sha256", "a" * 64)
            self.reject(*args, "--smoke", "--baseline-sha256", "a" * 64, "--candidate-sha256", "b" * 64)
            self.reject("--out", destination, "--baseline", exe, "--candidate", other)
            self.reject("--out", self.root, "--baseline", exe, "--candidate", exe, "--smoke")
            self.reject("--replay", self.root, "--candidate", exe)
            self.reject("--replay", self.root, "--pairs", "2")
            self.reject("--replay", self.root, "--smoke")
            self.reject("--replay", self.root, "--baseline-sha256", "a", "--candidate-sha256", "b")
            self.reject(*args, "--smoke")  # Missing psutil must fail before creating output.
        self.assertFalse(destination.exists())
        self.assertEqual(exe.read_bytes(), b"MZfixture")
        self.assertEqual(other.read_bytes(), b"bad")
        with self.assertRaisesRegex(ValueError, "local"):
            startup.local_path(Path("//host/share/file"))


if __name__ == "__main__":
    unittest.main()
