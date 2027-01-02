"""Offline exercises of the durable first-attempt protocol. No public visits."""
from datetime import timedelta
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pilot_journal as journal
from test_launch_pilot import fixture_host, p, trial


class Journal(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.marker, self.rows = trial()
        p.write(self.folder / "host.json", fixture_host())
        p.write(self.folder / "registration.json", self.marker)

    def command(self, op, **args):
        return journal.operate(self.folder, op, **args)

    def begin(self, row):
        with patch.object(journal, "inspect_host", return_value=fixture_host()), \
                patch.object(p.probe, "clock", return_value=row["start"]), \
                patch.object(p, "qualify", return_value=self.marker["reviews"]):
            return self.command("begin", reviews=self.folder, rehearsals=self.folder)

    def submit(self, row, ticket):
        response = {k: row[k] for k in ("observation", "inputs", "metrics")}
        with patch.object(p.probe, "clock", return_value=row["finish"]):
            return self.command("finish", response=dict(response, ticket=ticket))

    def test_retain_interruption_and_complete_schedule(self):
        first = self.rows[0]
        active = self.begin(first)
        self.assertEqual(self.command("status")["pending"], active["ticket"])
        with self.assertRaisesRegex(ValueError, "pending"):
            self.begin(first)
        with self.assertRaisesRegex(ValueError, "Unfinished"):
            self.command("export")
        with self.assertRaisesRegex(ValueError, "ticket"):
            self.submit(first, p.PIN)
        with patch.object(p.probe, "clock", return_value=first["finish"]):
            with self.assertRaisesRegex(ValueError, "ticket"):
                self.command("interrupt", interrupted=p.PIN)
            self.assertEqual(self.command("interrupt", interrupted=active["ticket"])["result"], "failed")
        with self.assertRaisesRegex(ValueError, "No pending"):
            self.submit(first, active["ticket"])
        with self.assertRaisesRegex(ValueError, "Every first"):
            self.command("export")
        for i, row in enumerate(self.rows[1:], 2):
            start = self.begin(row)
            self.assertEqual(self.submit(row, start["ticket"])["retained"], i)
        with self.assertRaisesRegex(ValueError, "exhausted"):
            self.begin(first)
        self.assertEqual(self.command("export"), {"exported": 30})
        self.assertEqual(p.derive(self.folder)["misses"], [dict(engine="dashdom", case=1, reason="failed")])
        self.assertNotIn("cold", p.derive(self.folder))
        self.assertTrue(self.command("status")["exported"])
        with self.assertRaisesRegex(ValueError, "exported"):
            self.command("export")
        (self.folder / "raw.jsonl").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.command("status")

    def test_first_ticket_waits_for_the_last_rehearsal_on_that_origin(self):
        first = self.rows[0]
        # Register immediately after the rehearsal. No slot may be reserved
        # until the full interval has elapsed, even across process restarts.
        self.marker["reviews"][0]["rehearsal_finished"] = first["start"]
        (self.folder / "registration.json").write_bytes(journal.encode(self.marker))
        begin = p.timepoint(first["start"])
        early = begin + timedelta(seconds=60, microseconds=-1)
        with self.assertRaisesRegex(ValueError, "pacing"):
            self.begin(dict(first, start=early.isoformat()))
        self.assertFalse(list(self.folder.glob("slot-*")))
        ticket = self.begin(dict(first, start=(begin + timedelta(seconds=60)).isoformat()))
        self.assertEqual(self.command("status")["pending"], ticket["ticket"])

    def test_fast_denials_cannot_bypass_origin_pacing(self):
        first = p.timepoint(self.rows[0]["start"])
        for i, row in enumerate(self.rows[:10]):
            begin = first + timedelta(seconds=i * 5)
            row.update(start=begin.isoformat(), finish=(begin + timedelta(seconds=1)).isoformat(),
                       observation={"result": "denied"}, metrics=None, inputs=None)
            self.submit(row, self.begin(row)["ticket"])
        with self.assertRaisesRegex(ValueError, "pacing"):
            self.begin(dict(self.rows[10], start=self.rows[9]["finish"]))
        self.assertEqual(self.command("status")["retained"], 10)

    def test_failed_write_and_late_recovery(self):
        row = self.rows[0]
        ticket = self.begin(row)["ticket"]
        with patch.object(journal.os, "link", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            self.submit(row, ticket)
        self.assertEqual(self.command("status")["pending"], ticket)
        with patch.object(p.probe, "clock", return_value=self.rows[11]["finish"]):
            self.assertEqual(self.command("interrupt", interrupted=ticket)["result"], "timeout")
        with self.assertRaises(FileExistsError):
            journal.publish(self.folder / "slot-01-start.json", b"bad")
        self.assertEqual(self.command("status")["retained"], 1)

    def test_short_quiet_interval_retained_but_never_scored_as_success(self):
        row = self.rows[0]
        ticket = self.begin(row)["ticket"]
        row["metrics"]["quiet_ns"] = row["metrics"]["wall_ns"]
        with self.assertRaisesRegex(ValueError, "Quiet interval"):
            self.submit(row, ticket)
        self.assertEqual(self.command("status")["pending"], ticket)
        row["metrics"]["quiet_ns"] = 299_999_999
        self.submit(row, ticket)
        marker, stored, pending = journal.checkpoint(self.folder)
        self.assertIsNone(pending)
        self.assertEqual(stored, [row])
        report = p.classify(stored + self.rows[1:], marker)
        self.assertEqual(report["misses"], [dict(engine="dashdom", case=1, reason="unsettled")])
        self.assertNotIn("cold", report)

    def test_retain_impossible_script_wait_without_timing_credit(self):
        row = self.rows[0]
        row["metrics"]["wall_ns"] = 500_000_000
        self.submit(row, self.begin(row)["ticket"])
        marker, stored, pending = journal.checkpoint(self.folder)
        self.assertEqual(stored, [row])
        self.assertIsNone(pending)
        report = p.classify(stored + self.rows[1:], marker)
        self.assertEqual(report["misses"], [dict(engine="dashdom", case=1, reason="request_pacing")])
        self.assertNotIn("cold", report)

    def test_offline_probe_matches_all_three_pins(self):
        host = p.r.read(p.RESULTS / "launch/pilot-control/offline-host.json")
        self.assertEqual(p.host_digest(host), "c482d540e181883ade68110cd66bfd4f50e6df475a8a78a02a5939f96c36a242")
        host["engines"]["lightpanda"]["sha256"] = host["engines"]["chromium"]["sha256"]
        with self.assertRaisesRegex(ValueError, "Different engine"):
            p.host_digest(host)

    def test_probe_and_revalidate_actual_collector(self):
        out = self.folder / "fresh"
        out.mkdir()
        with patch.object(journal, "inspect_host", return_value=fixture_host()):
            probe = journal.operate(out, "probe", label="unit test")
            self.assertEqual(probe["host_sha256"], self.marker["host_sha256"])
            self.assertEqual(p.r.read(out / "host.json"), fixture_host())
            with self.assertRaises(FileExistsError):
                journal.operate(out, "probe", label="unit test")
        with self.assertRaisesRegex(ValueError, "registered"):
            self.command("probe")
        with patch.object(p, "qualify", return_value=self.marker["reviews"]), \
                patch.object(journal, "inspect_host", return_value=dict(fixture_host(), cpu="different")), \
                self.assertRaisesRegex(ValueError, "Collector"):
            self.command("begin", reviews=self.folder, rehearsals=self.folder)
        self.assertFalse(list(self.folder.glob("slot-*")))

    def test_changed_review_host_or_history_stops_before_dispatch(self):
        with self.assertRaisesRegex(ValueError, "reviews"):
            self.command("begin")
        with patch.object(p, "qualify", return_value=[]), self.assertRaisesRegex(ValueError, "reviews"):
            self.command("begin", reviews=self.folder, rehearsals=self.folder)
        self.assertFalse(list(self.folder.glob("slot-*")))
        first = self.rows[0]
        active = self.begin(first)
        self.submit(first, active["ticket"])
        second = self.begin(self.rows[1])
        with self.assertRaisesRegex(ValueError, "ticket"):
            self.submit(self.rows[1], active["ticket"])
        self.assertNotEqual(second["ticket"], active["ticket"])
        path = self.folder / "slot-01-end.json"
        changed = p.r.read(path)
        changed["observation"] = {"result": "denied"}
        path.write_text(json.dumps(changed))
        with self.assertRaisesRegex(ValueError, "Previous"):
            self.command("status")
        (self.folder / "host.json").write_text(json.dumps(dict(fixture_host(), cpu="other")))
        with self.assertRaisesRegex(ValueError, "Host record"):
            self.command("status")

    def test_unexpected_files_and_out_of_order_writes(self):
        row = self.rows[0]
        ticket = self.begin(row)["ticket"]
        with self.assertRaisesRegex(ValueError, "fields"):
            self.submit(dict(row, inputs={"url": "raw request"}), ticket)
        self.assertEqual(self.command("status")["pending"], ticket)
        p.write(self.folder / "slot-03-start.json", {})
        with self.assertRaisesRegex(ValueError, "Gaps"):
            self.command("status")


if __name__ == "__main__":
    unittest.main()
