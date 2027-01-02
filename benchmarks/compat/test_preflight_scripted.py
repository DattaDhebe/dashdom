"""Offline checks for unscored, single-site rehearsals."""
from contextlib import redirect_stdout
import copy
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import preflight_scripted as probe
from preflight_scripted import r, collector

TASK = HERE / "practice/quotes.json"
ENGINES = {name: {"version": "1.2.3", "binary_sha256": r.digest(name)} for name in r.ENGINES}
REV = r.digest("revision")[:40]


class RehearsalTests(unittest.TestCase):
    def setUp(self):
        self.raw = r.read(TASK)
        self.row = probe.candidate(self.raw)
        self.observed = collector.observation(self.row, [], [self.row["after"]], 200, 1, 1)
        self.calls, self.saves = [], []
        self.sleep = self.enterContext(patch.object(probe.time, "sleep"))
        times = [datetime(2027, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=i*65 + n)
                 for i in range(4) for n in (0, 5)]
        self.enterContext(patch.object(probe, "clock", side_effect=[t.isoformat() for t in times]))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_published_runs_preserve_the_failed_reference_attempts_and_all_pins(self):
        directory = HERE.parents[1] / "docs/results/scripted-preflight"
        before = r.read(directory / "first.json")
        after = r.read(directory / "quotes.json")
        self.assertNotEqual(before["revision"], after["revision"])
        self.assertEqual(before["engines"], after["engines"])
        for report, fixed in ((before, False), (after, True)):
            expected = {name: "pass" if fixed or name == "dashdom" else "failed" for name in r.ENGINES}
            self.assertEqual(probe.inspect(self.row, report),
                             dict(ready_for_review=fixed, public_corpus_credit=0, outcomes=expected))

    def run_trial(self):
        def attempt(engine, row):
            self.calls.append((engine, row))
            return {"ready": True} if row is None else self.observed.copy()

        return probe.rehearse(self.row, REV, ENGINES, attempt, lambda obj: self.saves.append(copy.deepcopy(obj)))

    def test_offline_default_and_no_review_substitution(self):
        with patch.object(probe, "live") as live:
            self.assertEqual(probe.main([str(TASK)]), 0)
            live.assert_not_called()
        self.assertEqual(collector.selector(self.row), "body div.quote:nth-child(4) small.author:not(title)")
        self.assertRaises(ValueError, r.task, self.raw, "scripted")
        for update in (dict(documents=2), dict(before=None, button="Click"), dict(review_sha256=r.digest("x")),
                       dict(url="http://quotes.toscrape.com/js/"), dict(target_css=".a, .b")):
            self.assertRaises(ValueError, probe.candidate, dict(self.raw, **update))

    def test_host_check_never_passes_a_task_or_writes_a_trial(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = {engine: Path(tmp) / engine for engine in r.ENGINES}
            for name, path in paths.items():
                path.write_bytes(json.dumps(name).encode())
            args = ["--check-host"] + [arg for name in paths for arg in ("--" + name, str(paths[name]))]
            self.enterContext(patch.object(probe.sys, "platform", "linux"))
            self.enterContext(patch.object(probe.os, "geteuid", create=True, return_value=1000))
            self.enterContext(patch.object(probe, "identify", return_value=ENGINES))
            live = self.enterContext(patch.object(probe, "live", side_effect=AssertionError))
            invoke = self.enterContext(patch.object(collector, "invoke", return_value={"ready": True}))
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(probe.main(args), 0)
            self.assertEqual(json.loads(out.getvalue()),
                             dict(workers=ENGINES, study_visits=0, public_corpus_credit=0))
            self.assertEqual([call.args[0] for call in invoke.call_args_list], list(r.ENGINES))
            self.assertTrue(all(call.args[-1] is None for call in invoke.call_args_list))
            self.assertEqual(set(Path(tmp).iterdir()), set(paths.values()))
            for extra in ([str(TASK)], ["--live"], ["--output", "report.json"], ["--revision", REV]):
                with patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                    probe.main(args + extra)
            live.assert_not_called()
            self.assertEqual(invoke.call_count, 4)
            invoke.return_value = {"result": "unavailable"}
            with patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                probe.main(args)
            self.assertEqual(invoke.call_count, 5)

    def test_separate_report_first_attempt_pacing_and_privacy(self):
        report = self.run_trial()
        self.assertEqual(self.calls, [(name, row) for row in (None, self.row) for name in r.ENGINES])
        self.assertEqual(self.sleep.call_count, 3)
        self.assertTrue(all(c.args == (60,) for c in self.sleep.call_args_list))
        self.assertEqual(len(self.saves), 8)
        for saved in self.saves[::2]:
            self.assertIsNone(saved["attempts"][-1]["finished"])
            self.assertEqual(saved["attempts"][-1]["observation"], {"result": "failed"})
        self.assertEqual(self.saves[-1], report)
        self.assertNotIn(self.raw["after"], str(report))
        self.assertNotIn(self.raw["url"], str(report))
        self.assertNotEqual(report["format"], r.RESULT)
        self.assertEqual(report["public_corpus_credit"], 0)
        self.assertTrue(probe.inspect(self.row, report)["ready_for_review"])

    def test_success_requires_time_for_serial_gets_and_quiet_within_deadline(self):
        report = self.run_trial()
        last = report["attempts"][-1]
        start = datetime.fromisoformat(last["started"])
        for micros in (4_300_000, 80_000_000):
            last["finished"] = (start + timedelta(microseconds=micros)).isoformat()
            self.assertTrue(probe.inspect(self.row, report)["ready_for_review"])
        for micros in (0, 4_299_999, 80_000_001):
            last["finished"] = (start + timedelta(microseconds=micros)).isoformat()
            with self.subTest(micros=micros), self.assertRaisesRegex(ValueError, "duration"):
                probe.inspect(self.row, report)
        last["observation"] = {"result": "timeout"}
        self.assertEqual(probe.inspect(self.row, report)["outcomes"][last["engine"]], "timeout")
        last.update(finished=last["started"], observation={"result": "denied"})
        self.assertFalse(probe.inspect(self.row, report)["ready_for_review"])

    def test_rehearsal_cannot_finish_in_the_future(self):
        report = self.run_trial()
        end = datetime.fromisoformat(report["attempts"][-1]["finished"])
        with patch.object(probe, "datetime", wraps=datetime) as clock:
            clock.now.return_value = end - timedelta(microseconds=1)
            with self.assertRaisesRegex(ValueError, "timing"):
                probe.inspect(self.row, report)
            clock.now.return_value = end
            self.assertTrue(probe.inspect(self.row, report)["ready_for_review"])

    def test_all_workers_must_preflight_before_any_visit(self):
        attempt = Mock(side_effect=[{"ready": True}] * 3 + [{"result": "failed"}])
        save = Mock()
        with self.assertRaises(collector.PreflightError):
            probe.rehearse(self.row, REV, ENGINES, attempt, save)
        save.assert_not_called()
        self.assertTrue(all(c.args[1] is None for c in attempt.call_args_list))

    def test_wrong_or_missing_control_is_not_success(self):
        report = self.run_trial()
        for item in (dict(static_match=True), dict(subrequests=2), dict(script_issues=1),
                     dict(matches=2), dict(settled=False), dict(answer_sha256=r.digest("other"))):
            trial = copy.deepcopy(report)
            trial["attempts"][2]["observation"].update(item)
            self.assertFalse(probe.inspect(self.row, trial)["ready_for_review"])
        report["attempts"][0]["observation"] = {"result": "denied"}
        self.assertEqual(probe.inspect(self.row, report)["outcomes"]["dashdom"], "denied")

    def test_reject_changed_task_timestamps_order_or_unsafe_output(self):
        report = self.run_trial()
        self.assertRaises(ValueError, probe.inspect, dict(self.row, after="wrong"), report)
        self.assertRaises(ValueError, probe.inspect, self.row, dict(report, public_corpus_credit=1))
        for replacement in (dict(engine="dashdom"), dict(started=report["attempts"][0]["finished"]),
                            dict(finished="2027-01-01T00:00:00"), dict(url="private")):
            trial = copy.deepcopy(report)
            trial["attempts"][1].update(replacement)
            self.assertRaises(ValueError, probe.inspect, self.row, trial)
        report["attempts"].pop()
        self.assertRaises(ValueError, probe.inspect, self.row, report)

    def test_checks_browser_brand_and_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = {name: Path(temp)/name for name in r.ENGINES}
            for name, path in paths.items():
                path.write_text(name, encoding="ascii")
            versions = [subprocess.CompletedProcess([], 0, label+b" 1.2.3\n") for label in
                        (b"dashdom", b"Google Chrome", b"Microsoft Edge", b"Mozilla Firefox")]
            with patch.object(probe.subprocess, "run", side_effect=versions):
                pins = probe.identify(paths)
                collector.verify({"engines": pins}, paths)
            versions[2].stdout = b"Microsoft Edge 1.2.3 unknown\n"
            with patch.object(probe.subprocess, "run", side_effect=versions):
                self.assertEqual(probe.identify(paths), pins)
            with patch.object(probe.subprocess, "run", side_effect=[versions[0], versions[2]]):
                self.assertRaises(collector.PreflightError, probe.identify, paths)
            versions[2].stdout = b"Microsoft Edge 1.2.3 unexpected\n"
            with patch.object(probe.subprocess, "run", side_effect=versions):
                self.assertRaises(collector.PreflightError, probe.identify, paths)


if __name__ == "__main__":
    unittest.main()
