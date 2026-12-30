"""Local SQLite admission, recovery and fencing tests. No workers or transport."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from journal import Journal, MAX_JOBS
from scheduler import SchedulerError

FINGERPRINT = "a" * 64
TASK = ("team", "reader", "task", "intro")


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path = self.root / "private #1%.sqlite"

    def start(self):
        first = Journal(self.path, "r1", FINGERPRINT, None)
        self.error(first.admit, *TASK)
        seen = []
        first.restore(seen.append)
        self.assertEqual(seen, [[]])
        return first

    def error(self, method, *args):
        with self.assertRaises(SchedulerError) as caught:
            method(*args)
        self.assertEqual((str(caught.exception), caught.exception.code), ("journal_error", "journal_error"))

    def inspect(self):
        with closing(sqlite3.connect(self.path, timeout=0)) as db:
            revisions = db.execute("SELECT revision FROM revisions ORDER BY seq").fetchall()
            statuses = db.execute("SELECT status FROM jobs ORDER BY seq").fetchall()
            return [r for r, in revisions], [s for s, in statuses]

    def test_creation_is_exclusive_and_recovery_never_creates(self):
        self.error(Journal, Path("relative"), "r1", FINGERPRINT, None)
        self.error(Journal, self.path, "r2", FINGERPRINT, "r1")
        self.error(Journal, self.root, "r2", FINGERPRINT, "r1")
        self.error(Journal, self.path, "r1", "https://example.org", None)
        self.assertFalse(self.path.exists())
        first = self.start()
        self.error(Journal, self.path, "r2", FINGERPRINT, None)
        self.error(first.restore, self.fail)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o077, 0)
            self.path.chmod(0o644)
            self.error(first.admit, *TASK)
            self.error(Journal, self.path, "r2", FINGERPRINT, "r1")

    def test_order_and_interrupted_claims_survive_recovery(self):
        first = self.start()
        jobs = [TASK, ("second", "other", "task", "guide"), ("team", "reader", "alpha", "intro"),
                ("team", "reader", "end", "index"), ("team", "reader", "last", "intro")]
        for row in jobs:
            first.admit(*row)
        for name in ("task", "alpha", "end"):
            first.transition("team", name, "pending", "running")
        first.transition("team", "alpha", "running", "done")
        first.transition("team", "end", "running", "failed")
        first.transition("team", "last", "pending", "cancelled")
        statuses = ["lost", "pending", "done", "failed", "cancelled"]
        expected = [(*job, status) for job, status in zip(jobs, statuses, strict=True)]
        second = Journal(self.path, "r2", FINGERPRINT, "r1")
        seen = []
        second.restore(seen.append)
        self.assertEqual(seen, [expected])
        self.assertEqual(self.inspect(), (["r1", "r2"], statuses))
        third = Journal(self.path, "r3", FINGERPRINT, "r2")
        third.restore(seen.append)
        self.assertEqual(seen, [expected, expected])
        self.error(third.admit, *TASK)
        self.error(second.transition, "second", "task", "pending", "running")
        self.error(first.admit, "team", "reader", "later", "index")

    def test_prior_revision_and_policy_checked_before_callback(self):
        self.start()
        Journal(self.path, "r2", FINGERPRINT, "r1").restore(lambda rows: None)
        self.error(Journal, self.path, "r2", FINGERPRINT, "r2")
        for revision, previous, policy in [("r1", "r2", FINGERPRINT), ("r3", "r1", FINGERPRINT),
                                           ("r3", "r2", "b"*64)]:
            candidate = Journal(self.path, revision, policy, previous)
            self.error(candidate.restore, self.fail)
            self.error(candidate.admit, *TASK)
        self.assertEqual(self.inspect(), (["r1", "r2"], []))

    def test_validate_runs_under_lock_and_failure_preserves_owner(self):
        first = self.start()
        first.admit(*TASK)
        first.transition("team", "task", "pending", "running")
        second = Journal(self.path, "r2", FINGERPRINT, "r1")

        def reject(rows):
            self.assertEqual(rows, [(*TASK, "lost")])
            self.assertEqual(self.inspect(), (["r1"], ["running"]))
            with closing(sqlite3.connect(self.path, timeout=0)) as db:
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("BEGIN IMMEDIATE")
            raise SchedulerError("invalid_config")

        callback = Mock(side_effect=reject)
        with self.assertRaisesRegex(SchedulerError, "invalid_config"):
            second.restore(callback)
        callback.assert_called_once()
        self.assertEqual(self.inspect(), (["r1"], ["running"]))
        first.transition("team", "task", "running", "done")
        second.restore(lambda rows: self.assertEqual(rows, [(*TASK, "done")]))

    def test_failed_revision_write_rolls_back_status_update(self):
        first = self.start()
        first.admit(*TASK)
        first.transition("team", "task", "pending", "running")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""CREATE TRIGGER refuse BEFORE INSERT ON revisions
                          BEGIN SELECT RAISE(ABORT, 'local storage details'); END""")
        seen = []
        self.error(Journal(self.path, "r2", FINGERPRINT, "r1").restore, seen.append)
        self.assertEqual(seen, [[(*TASK, "lost")]])
        self.assertEqual(self.inspect(), (["r1"], ["running"]))

    def test_alias_and_expected_state_constraints(self):
        owner = self.start()
        for index in range(4):
            args = list(TASK)
            args[index] = "https://example.org/secret"
            self.error(owner.admit, *args)
        owner.admit(*TASK)
        self.error(owner.admit, *TASK)
        self.error(owner.transition, "team", "absent", "pending", "running")
        self.error(owner.transition, "team", "task", "running", "done")
        self.error(owner.transition, "team", "task", "pending", "done")
        owner.transition("team", "task", "pending", "running")
        self.error(owner.transition, "team", "task", "pending", "running")
        owner.transition("team", "task", "running", "lost")
        self.error(owner.transition, "team", "task", "lost", "pending")
        self.assertEqual(self.inspect(), (["r1"], ["lost"]))
        self.assertNotIn(b"secret", self.path.read_bytes())

    def test_removed_and_replaced_file_refused(self):
        first = self.start()
        original = self.path.rename(self.root / "original")
        self.error(first.admit, *TASK)
        self.assertFalse(self.path.exists())
        shutil.copy2(original, self.path)
        self.error(first.admit, *TASK)
        self.assertEqual(self.inspect(), (["r1"], []))
        self.path.write_bytes(b"unusable file")
        self.error(Journal(self.path, "r2", FINGERPRINT, "r1").restore, self.fail)

    def test_concurrent_recovery_has_one_owner(self):
        self.start()
        barrier = Barrier(2)

        def recover(revision):
            candidate = Journal(self.path, revision, FINGERPRINT, "r1")
            barrier.wait(timeout=5)
            try:
                candidate.restore(lambda rows: self.assertEqual(rows, []))
                return revision
            except SchedulerError as exc:
                self.assertEqual(exc.code, "journal_error")
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(recover, ("r2", "r3")))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(self.inspect(), (["r1", next(filter(None, results))], []))

    def test_no_history_dropped_at_limit(self):
        owner = self.start()
        self.assertEqual(MAX_JOBS, 16384)
        sql = "INSERT INTO jobs(workspace,actor,job_id,slot,status) VALUES ('team','user',?,'intro','done')"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany(sql, ((f"j{i}",) for i in range(MAX_JOBS)))
        self.error(owner.admit, *TASK)
        second = Journal(self.path, "r2", FINGERPRINT, "r1")
        second.restore(lambda rows: self.assertEqual(len(rows), MAX_JOBS))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(sql, ("overflow",))
        self.error(Journal(self.path, "r3", FINGERPRINT, "r2").restore, self.fail)
        revisions, statuses = self.inspect()
        self.assertEqual((revisions, len(statuses)), (["r1", "r2"], MAX_JOBS + 1))


if __name__ == "__main__":
    unittest.main()
