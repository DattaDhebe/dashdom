"""Replay both recorded rehearsals and reject false public-pilot credit."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch_pilot as p


def fixture_host():
    engines = p.r.read(p.RESULTS / "launch/protocol-three/report.json")["schedule"]["engines"]
    return dict(os="Linux-test-x86_64", cpu="test cpu", logical_cpus=2, host="unit test", runtime="3.13",
                engines=engines, concurrency=1, deadline_s=80, sample_ms=5, startup="fresh", quiet_ms=300)


def trial():
    tasks = p.candidates()
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    registration = dict(plan_sha256=p.PIN, host_sha256=p.host_digest(fixture_host()),
                        registered_at=now.isoformat(), reviews=[])
    for task in tasks:
        registration["reviews"].append(dict(task_sha256=p.r.digest(task),
                                            review_sha256=p.r.digest(["review", task]),
                                            rehearsal_sha256=p.r.digest(["practice", task]),
                                            rehearsal_finished=(now - timedelta(seconds=60)).isoformat()))
    rows = []
    for key in p.schedule():
        task = tasks[key["case"] - 1]
        obs = dict(result="observed", http=200, documents=1, subrequests=task["subrequests"],
                   static_match=False, initialized=True, settled=True, script_issues=0, matches=1,
                   clicks=0, answer_sha256=p.r.text_digest(task["after"]))
        responses = [p.r.digest(["fixture", task, i]) for i in range(1 + task["subrequests"])]
        trace = dict(static_sha256=responses[0], responses=responses,
                     gaps=[p.request_gap("script" if i else "document", b"", "/", 0, 2_000_000_000)
                           for i in range(len(responses))])
        if task["subrequests"]:
            # The first subrequest follows static processing and the scripted handshake.
            trace["gaps"][1]["waited_ns"] += 10_000_000
        sample = dict(wall_ns=1_000_000_000 + 2_000_000_000 * task["subrequests"] + key["case"] * 10**7,
                      startup_ns=5_000_000, quiet_ns=300_000_000, handshake_bytes=1000,
                      calls=list(p.COMMANDS[key["engine"]][1]),
                      peak_tree_rss_bytes=1048576, memory_samples=10, response_bytes=100,
                      mcp_calls=None if key["engine"] == "chromium" else 2, clean=True)
        rows.append(dict(key, registration=p.r.digest(registration), start=now.isoformat(), metrics=sample, inputs=trace,
                         finish=(now + timedelta(seconds=16)).isoformat(), observation=obs))
        now += timedelta(seconds=20)
    return registration, rows


class Pilot(unittest.TestCase):
    def test_drafts_and_locked_control(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "questions"
            p.drafts(out)
            self.assertEqual(len(list(out.glob("*-review.json"))), 10)
            template = p.r.read(out / "host.json")
            with self.assertRaises(ValueError):
                p.host_digest(template)
            for field in ("os", "cpu", "logical_cpus", "host", "runtime"):
                template[field] = fixture_host()[field]
            self.assertEqual(p.host_digest(template), p.host_digest(fixture_host()))
            for path in out.glob("*-review.json"):
                self.assertTrue(all(v is None for v in p.r.read(path)["review"].values()))
            with self.assertRaises(FileExistsError):
                p.drafts(out)
        first, fixed = p.practice()
        self.assertFalse(first["ready_for_review"])
        self.assertTrue(fixed["ready_for_review"])
        self.assertEqual(fixed["public_corpus_credit"], 0)

    def test_plan_is_not_a_score(self):
        data = p.verify(p.RESULTS / "launch/pilot/v2")
        self.assertEqual([r["untested"] for r in data["rows"]], [10, 10, 10])
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "pilot"
            self.assertEqual(p.plan(dest), data)
            data["rows"][0]["correct"] = 1
            (dest / "report.json").write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                p.verify(dest)

    def test_only_the_revised_plan_can_be_registered(self):
        old = p.verify(p.RESULTS / "launch/pilot")
        self.assertEqual(old["plan_sha256"], p.ORIGINAL)
        original, current = p.candidates(archived=True), p.candidates()
        self.assertEqual([i for i, (a, b) in enumerate(zip(original, current), 1) if a != b], [4])
        self.assertEqual(current[3]["target_id"], "withDocumentWrite")
        marker, rows = trial()
        marker["plan_sha256"] = p.ORIGINAL
        with self.assertRaisesRegex(ValueError, "superseded"):
            p.classify(rows, marker, archived=True)
        with self.assertRaisesRegex(ValueError, "registration"):
            p.classify(rows, marker)
        mixed = [dict(key, status="untested", reason="review_pending") for key in p.schedule()]
        mixed[3].update(list(p.schedule(archived=True))[3])
        with self.assertRaisesRegex(ValueError, "different task"):
            p.classify(mixed)

    def test_issues_and_static_matches_are_not_successes(self):
        marker, records = trial()
        records[0]["observation"]["static_match"] = True
        records[1]["observation"]["script_issues"] = 1
        records[2]["observation"]["matches"] = 2
        records[3]["observation"]["subrequests"] += 1
        records[4]["observation"]["clicks"] = 1
        records[5]["observation"] = {"result": "partial"}
        records[6]["observation"] = {"result": "unavailable"}
        records[7]["observation"] = {"result": "timeout"}
        records[8]["observation"]["answer_sha256"] = p.r.text_digest("wrong")
        summary = p.classify(records, marker)["rows"][0]
        self.assertEqual((summary["correct"], summary["partial"], summary["failed"],
                          summary["unavailable"], summary["total"]), (1, 1, 7, 1, 10))

    def test_performance_requires_all_correct_matching_measured_inputs(self):
        registration, records = trial()
        report = p.classify(records, registration)
        self.assertEqual(report["misses"], [])
        self.assertEqual(report["cold"]["dashdom"], dict(n=10, median_ms=5065, p95_ms=13080,
                         tasks_per_active_s=10000 / 60550, mcp_calls=20, response_bytes=1000,
                         peak_tree_rss_bytes=1048576))
        self.assertIsNone(report["cold"]["chromium"]["mcp_calls"])
        records[1]["inputs"]["responses"][1] = p.r.digest("updated script")
        self.assertNotIn("cold", p.classify(records, registration))
        records[2]["observation"] = {"result": "denied"}
        records[2]["metrics"] = None
        report = p.classify(records, registration)
        self.assertEqual(report["misses"], [dict(engine="dashdom", case=3, reason="denied")])
        self.assertEqual(report["timing_withheld"], ["different_inputs", "incomplete_measurements",
                                                     "incorrect_or_unavailable"])
        self.assertNotIn("cold", report)
        for field, value in (("response_bytes", True), ("mcp_calls", None), ("wall_ns", 17 * 10**9)):
            marker, rows = trial()
            rows[0]["metrics"][field] = value
            with self.assertRaises(ValueError):
                p.classify(rows, marker)

    def test_evidence_cannot_be_reused_across_document_types(self):
        for field in ("task_sha256", "review_sha256", "host_sha256", "plan_sha256"):
            with self.subTest(field=field):
                marker, rows = trial()
                check = marker["reviews"][0]
                check["rehearsal_sha256"] = marker[field] if field in marker else check[field]
                for row in rows:
                    row["registration"] = p.r.digest(marker)
                with self.assertRaisesRegex(ValueError, "Repeated evidence"):
                    p.validate_prefix([], marker)
                with self.assertRaisesRegex(ValueError, "Repeated evidence"):
                    p.classify(rows, marker)

    def test_report_dates_follow_each_engines_first_start(self):
        marker, rows = trial()
        # Each engine's first attempt crosses midnight, long after registration.
        for i, row in enumerate(rows):
            start = datetime(2027, 1, 2 + i // 10, 23, 59, 59, tzinfo=timezone.utc)
            start += timedelta(seconds=20 * (i % 10))
            row.update(start=start.isoformat(), finish=(start + timedelta(seconds=16)).isoformat())
        with patch.object(p, "datetime", wraps=datetime) as clock:
            clock.now.return_value = p.timepoint(rows[-1]["finish"])
            report = p.classify(rows, marker)
        self.assertEqual([row["date"] for row in report["rows"]], ["2027-01-02", "2027-01-03", "2027-01-04"])

    def test_future_registration_and_attempts_rejected_on_replay_and_before_dispatch(self):
        marker, rows = trial()
        before = p.timepoint(marker["registered_at"]) - timedelta(microseconds=1)
        with patch.object(p, "datetime", wraps=datetime) as clock:
            clock.now.return_value = before
            with self.assertRaisesRegex(ValueError, "Registration is in the future"):
                p.validate_prefix([], marker)
            with self.assertRaisesRegex(ValueError, "Registration is in the future"):
                p.classify(rows, marker)
        with patch.object(p, "datetime", wraps=datetime) as clock:
            clock.now.return_value = p.timepoint(rows[0]["start"])
            p.validate_prefix([], marker)
            with self.assertRaisesRegex(ValueError, "Attempt is in the future"):
                p.validate_prefix(rows[:1], marker)
            with self.assertRaisesRegex(ValueError, "Attempt is in the future"):
                p.classify(rows, marker)

    def test_rehearsal_to_first_visit_obeys_each_origins_delay(self):
        marker, rows = trial()
        # Only case 2 needs a further 20 seconds. Case 1 can start now.
        start = p.timepoint(rows[0]["start"])
        for seconds, expected in ((-40, None), (-39, "pacing"), (1, "after registration")):
            marker["reviews"][1]["rehearsal_finished"] = (start + timedelta(seconds=seconds)).isoformat()
            for row in rows:
                row["registration"] = p.r.digest(marker)
            if expected:
                if seconds < 0:
                    p.validate_prefix(rows[:1], marker)
                with self.assertRaisesRegex(ValueError, expected):
                    p.validate_prefix(rows[:2], marker)
                with self.assertRaisesRegex(ValueError, expected):
                    p.classify(rows, marker)
            else:
                self.assertIn("cold", p.classify(rows, marker))

    def test_rss_sample_count_bounded_by_measured_wall_time(self):
        marker, rows = trial()
        metrics = rows[3]["metrics"]  # No external resources in case 4.
        metrics.update(wall_ns=310_000_000, memory_samples=63)
        self.assertIn("cold", p.classify(rows, marker))
        metrics["wall_ns"] -= 1
        with self.assertRaisesRegex(ValueError, "Too many memory samples"):
            p.validate_prefix(rows[:4], marker)
        with self.assertRaisesRegex(ValueError, "Too many memory samples"):
            p.classify(rows, marker)
        metrics["memory_samples"] = 62
        self.assertIn("cold", p.classify(rows, marker))
        metrics["memory_samples"] = 0
        self.assertEqual(p.classify(rows, marker)["timing_withheld"], ["incomplete_measurements"])

    def test_quiet_window_must_follow_startup_even_when_settled_is_true(self):
        marker, rows = trial()
        for row in rows[3::10]:
            row["metrics"].update(startup_ns=5_000_000, wall_ns=305_000_000)
        self.assertIn("cold", p.classify(rows, marker))
        for row in rows[3::10]:
            row["metrics"]["quiet_ns"] -= 1
        result = p.classify(rows, marker)
        self.assertEqual(result["misses"], [dict(engine=e, case=4, reason="unsettled") for e in p.PINS])
        self.assertNotIn("cold", result)
        rows[0]["metrics"].update(wall_ns=5_000_000, startup_ns=1_000_000, quiet_ns=4_000_000, memory_samples=2)
        self.assertEqual(p.classify(rows, marker)["misses"][0]["reason"], "unsettled")
        rows[0]["metrics"]["quiet_ns"] += 1
        with self.assertRaisesRegex(ValueError, "Quiet interval"):
            p.validate_prefix(rows[:1], marker)
        with self.assertRaisesRegex(ValueError, "Quiet interval"):
            p.classify(rows, marker)

    def test_incomplete_worker_cannot_earn_a_correct_read(self):
        marker, rows = trial()
        rows[0]["metrics"].update(calls=["dashdom_extract"], mcp_calls=1)
        rows[10]["metrics"].update(calls=["evaluate", "goto"])
        rows[20]["metrics"].update(calls=["Runtime.evaluate"])
        rows[21]["metrics"].update(handshake_bytes=0)
        rows[22]["metrics"].update(startup_ns=0)
        result = p.classify(rows, marker)
        self.assertEqual([m["reason"] for m in result["misses"]], ["incomplete_worker"] * 5)
        self.assertNotIn("cold", result)
        for key, value in (("quiet_ns", True), ("startup_ns", -1), ("handshake_bytes", 0.0),
                           ("calls", ["other"]), ("calls", None), ("mcp_calls", 2)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                p.validate_prefix([dict(rows[0], metrics=dict(rows[0]["metrics"], **{key: value}))], marker)
        for key in ("quiet_ns", "startup_ns", "handshake_bytes", "calls"):
            metrics = rows[0]["metrics"].copy()
            del metrics[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                p.validate_prefix([dict(rows[0], metrics=metrics)], marker)

    def test_independent_same_response_control_is_required_for_correctness(self):
        marker, rows = trial()
        rows[0]["inputs"] = None
        rows[1]["inputs"]["static_sha256"] = p.r.digest("other document")
        rows[2]["inputs"]["responses"].pop()
        rows[3]["metrics"] = None
        result = p.classify(rows, marker)
        self.assertEqual([m["reason"] for m in result["misses"]],
                         ["missing_inputs", "changed_control", "incomplete_inputs", "missing_worker_evidence"])
        self.assertEqual(result["rows"][0]["correct"], 6)
        self.assertNotIn("cold", result)
        for trace in [[], ["invalid"], [p.r.digest(1)] * 10]:
            rows[1]["inputs"]["responses"] = trace
            with self.assertRaises(ValueError):
                p.classify(rows, marker)
        marker, rows = trial()
        rows[0]["metrics"]["input_sha256"] = p.r.digest([])
        with self.assertRaises(ValueError):
            p.classify(rows, marker)

    def test_robots_policy_and_actual_wait_are_distinct(self):
        rules = b"User-agent: *\nCrawl-delay: 2.5\nDisallow: /denied\n"
        with self.assertRaises(p.collect.Unavailable):
            p.request_gap("script", rules, "/denied", 0, 3_000_000_000)
        gap = p.request_gap("script", rules, "/accepted", 500_000_000, 3_000_000_000)
        self.assertEqual(gap, dict(kind="script", minimum_ns=2_500_000_000, waited_ns=2_500_000_000))
        marker, rows = trial()
        for i, row in enumerate(rows[::10]):
            row["inputs"]["gaps"][1] = dict(gap, waited_ns=gap["waited_ns"] + 10_000_000 + i)
        self.assertIn("cold", p.classify(rows, marker))
        for key, value in (("kind", "xhr"), ("minimum_ns", 2_000_000_000)):
            rows[0]["inputs"]["gaps"][1] = dict(gap, waited_ns=2_510_000_000, **{key: value})
            report = p.classify(rows, marker)
            self.assertEqual(report["timing_withheld"], ["different_inputs"])
            self.assertEqual(report["misses"], [])
        rows[0]["inputs"]["gaps"][1] = dict(gap, waited_ns=2_499_999_999)
        report = p.classify(rows, marker)
        self.assertEqual(report["misses"], [dict(engine="dashdom", case=1, reason="request_pacing")])
        self.assertNotIn("cold", report)

    def test_serial_waits_must_fit_the_scripted_read(self):
        marker, rows = trial()
        row = rows[7]
        sample, gaps = row["metrics"], row["inputs"]["gaps"]
        # The first gap includes work before the scripted process starts.
        # The remaining five waits occur entirely inside that process.
        gaps[1]["waited_ns"] += 500_000_000
        gaps[-1]["waited_ns"] += 10_000_000
        sample["wall_ns"] = 12_010_000_000 + sample["startup_ns"] + sample["quiet_ns"]
        self.assertIn("cold", p.classify(rows, marker))
        for cost in (1_200_000_000, sample["wall_ns"] - 1):
            with self.subTest(wall_ns=cost), patch.dict(sample, wall_ns=cost):
                report = p.classify(rows, marker)
                self.assertEqual(report["misses"], [dict(engine="dashdom", case=8, reason="request_pacing")])
                self.assertNotIn("cold", report)

    def test_document_precedes_worker_and_first_resource_follows_startup(self):
        marker, rows = trial()
        rows[0]["inputs"]["gaps"][1]["waited_ns"] = 2_004_999_999
        rows[3]["metrics"]["wall_ns"] = 14_000_002_000
        report = p.classify(rows, marker)
        self.assertEqual(report["misses"], [dict(engine="dashdom", case=i, reason="request_pacing")
                                            for i in (1, 4)])
        self.assertNotIn("cold", report)

    def test_missing_impossible_and_malformed_request_gaps(self):
        marker, rows = trial()
        rows[0]["inputs"]["gaps"] = None
        rows[1]["inputs"]["gaps"].pop()
        # The seventh wait and subsequent quiet interval cannot fit in the slot.
        rows[7]["inputs"]["gaps"][-1]["waited_ns"] = 4_000_000_000
        report = p.classify(rows, marker)
        self.assertEqual([m["reason"] for m in report["misses"]],
                         ["missing_pacing", "missing_pacing", "request_pacing"])
        self.assertNotIn("cold", report)
        for key, value in (("kind", "script"), ("minimum_ns", 1_999_999_999), ("minimum_ns", 30_000_000_001),
                           ("waited_ns", True), ("waited_ns", -1), ("url", "private")):
            marker, rows = trial()
            rows[0]["inputs"]["gaps"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                p.validate_prefix(rows[:1], marker)

    def test_registered_host_and_metric_replay(self):
        marker, rows = trial()
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            p.write(out / "registration.json", marker)
            p.write(out / "host.json", fixture_host())
            (out / "raw.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
            p.write(out / "report.json", p.derive(out))
            self.assertEqual(len(p.verify(out)["cold"]), 3)
            report = p.verify(out)
            report["rows"][0]["failed"] = False
            (out / "report.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "differs"):
                p.verify(out)
            host = fixture_host()
            host["cpu"] = "changed"
            (out / "host.json").write_text(json.dumps(host))
            with self.assertRaisesRegex(ValueError, "Host record changed"):
                p.derive(out)
            for key, value in (("os", "Windows"), ("concurrency", True), ("quiet_ms", 1),
                               ("engines", {}), ("startup", "warm")):
                with self.assertRaises(ValueError):
                    p.host_digest(dict(host, **{key: value}))

    def test_input_identity_order_and_pacing(self):
        registration, records = trial()
        self.assertEqual(p.classify(records, registration)["rows"][0]["correct"], 10)
        for bad in [records[1:], records[1:] + records[:1], records + records[-1:],
                    records[:1] + records[:1] + records[2:]]:
            with self.assertRaises(ValueError):
                p.classify(bad, registration)
        records[1]["finish"] = records[3]["finish"]
        with self.assertRaises(ValueError):
            p.classify(records, registration)
        with self.assertRaises(ValueError):
            p.classify(records)

    def test_review_round_trip_and_changed_task(self):
        # Temporary records exercise the registration path without visiting a site.
        fixture = p.r.read(p.RESULTS / "scripted-preflight/quotes.json")
        _, attempts = trial()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            drafts, notes, runs = (root / x for x in ("drafts", "notes", "runs"))
            p.drafts(drafts)
            notes.mkdir()
            runs.mkdir()
            for i, row in enumerate(p.candidates(), 1):
                path = drafts / f"{i:02}-review.json"
                review = p.r.read(path)
                review["review"] = dict(reviewed_on="2025-01-01", reviewer_ref="unit-test",
                                        purpose="Test review seal", permission="No network",
                                        control="Synthetic control", request_basis="Test input")
                path.write_text(json.dumps(review), encoding="utf8")
                sealed = p.review_tasks.record(notes, path)
                for index, attempt in enumerate(fixture["attempts"]):
                    start = datetime(2026, 12, i, tzinfo=timezone.utc) + timedelta(seconds=index * 80)
                    attempt.update(started=start.isoformat(), finished=(start + timedelta(seconds=20)).isoformat())
                    attempt["observation"] = attempts[i - 1]["observation"]
                fixture["task_sha256"] = p.r.digest(row)
                p.write(runs / f"{i:02}.json", fixture)
            checked = p.qualify(notes, runs)
            self.assertEqual(checked[-1]["rehearsal_finished"], fixture["attempts"][-1]["finished"])
            self.assertEqual([x["task_sha256"] for x in checked],
                             [p.r.digest(row) for row in p.candidates()])
            # A valid seal for a revised question cannot qualify the original.
            (notes / (sealed["review_sha256"] + ".json")).unlink()
            review["task"]["after"] = "Some other answer"
            path.write_text(json.dumps(review), encoding="utf8")
            p.review_tasks.record(notes, path)
            with self.assertRaisesRegex(ValueError, "Review does not bind"):
                p.qualify(notes, runs)

    def test_missing_reviews_do_not_qualify(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                p.qualify(Path(folder), Path(folder))


if __name__ == "__main__":
    unittest.main()
