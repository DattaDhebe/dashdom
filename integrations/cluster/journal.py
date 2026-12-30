"""Optional SQLite admission journal for a single host-managed coordinator.

Use a private local directory, including its inherited ACL on Windows. Recovery
requires stopping the previous coordinator and its workers first. A database
revision fences journal mutations only. It cannot stop a remote worker.
"""
from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys

if __package__:
    from .scheduler import SchedulerError, _name
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from scheduler import SchedulerError, _name

MAX_JOBS = 16384
TRANSITIONS = {"pending": ("running", "cancelled"), "running": ("done", "failed", "lost")}


def _check(valid):
    if not valid:
        raise SchedulerError("journal_error")


def _identity(info):
    _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    if os.name == "posix":
        _check(info.st_uid == os.geteuid() and not info.st_mode & 0o077)
    return info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)


class Journal:
    def __init__(self, path: Path, revision: str, fingerprint: str, recover_after_stop: str | None):
        _check(isinstance(path, Path) and path.is_absolute())
        _check(type(fingerprint) is str and re.fullmatch("[0-9a-f]{64}", fingerprint))
        for value in [revision] + ([] if recover_after_stop is None else [recover_after_stop]):
            _check(type(value) is str and re.fullmatch("[A-Za-z0-9_-]{1,64}", value))
        _check(revision != recover_after_stop)
        self._path, self._revision = path, revision
        self._fingerprint, self._previous = fingerprint, recover_after_stop
        self._active = False
        try:
            if recover_after_stop is None:
                fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
                try:
                    self._identity = _identity(os.fstat(fd))
                finally:
                    os.close(fd)
            else:
                self._identity = _identity(path.lstat())
        except (OSError, ValueError):
            raise SchedulerError("journal_error") from None

    def _fence(self, db, expected):
        current = db.execute("SELECT revision, fingerprint FROM revisions ORDER BY seq DESC LIMIT 1").fetchone()
        _check(current == (expected, self._fingerprint))

    @contextmanager
    def _transaction(self, *, restore=False):
        _check(self._active != restore)
        try:
            _check(_identity(self._path.lstat()) == self._identity)
            # mode=rw prevents implicit recreation. Closing rolls back any
            # uncommitted transaction, including failures in the callback.
            with closing(sqlite3.connect(self._path.as_uri() + "?mode=rw", uri=True,
                                         timeout=2, isolation_level=None)) as db:
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4096)
                db.execute("PRAGMA synchronous=EXTRA")
                db.execute("PRAGMA fullfsync=ON")
                _check(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
                db.execute("BEGIN IMMEDIATE")
                _check(_identity(self._path.lstat()) == self._identity)
                if not restore:
                    self._fence(db, self._revision)
                yield db
                _check(_identity(self._path.lstat()) == self._identity)
                db.execute("COMMIT")
        except (sqlite3.Error, OSError, UnicodeError, OverflowError):
            raise SchedulerError("journal_error") from None

    def restore(self, validate):
        """Validate ordered scheduler state before taking ownership of the revision."""
        with self._transaction(restore=True) as db:
            if self._previous is None:
                db.execute("""CREATE TABLE revisions (
                    seq INTEGER PRIMARY KEY, revision TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL)""")
                db.execute("""CREATE TABLE jobs (
                    seq INTEGER PRIMARY KEY, workspace TEXT NOT NULL, actor TEXT NOT NULL,
                    job_id TEXT NOT NULL, slot TEXT NOT NULL, status TEXT NOT NULL,
                    UNIQUE(workspace, job_id))""")
            else:
                self._fence(db, self._previous)
                _check(db.execute("SELECT 1 FROM revisions WHERE revision=?", (self._revision,)).fetchone() is None)
            _check(db.execute("SELECT count(*) FROM jobs").fetchone()[0] <= MAX_JOBS)
            rows = db.execute("""SELECT workspace, actor, job_id, slot,
                CASE status WHEN 'running' THEN 'lost' ELSE status END FROM jobs ORDER BY seq""").fetchall()
            _check(validate(rows) is not False)
            db.execute("UPDATE jobs SET status='lost' WHERE status='running'")
            db.execute("INSERT INTO revisions(revision, fingerprint) VALUES (?, ?)",
                       (self._revision, self._fingerprint))
        self._active = True

    def admit(self, workspace, actor, job_id, slot):
        _check(all(map(_name, (workspace, actor, job_id, slot))))
        with self._transaction() as db:
            _check(db.execute("SELECT count(*) FROM jobs").fetchone()[0] < MAX_JOBS)
            db.execute("""INSERT INTO jobs(workspace, actor, job_id, slot, status)
                          VALUES (?, ?, ?, ?, 'pending')""", (workspace, actor, job_id, slot))

    def transition(self, workspace, job_id, expected, new):
        _check(_name(workspace) and _name(job_id) and _name(expected) and _name(new)
               and new in TRANSITIONS.get(expected, ()))
        with self._transaction() as db:
            changed = db.execute("UPDATE jobs SET status=? WHERE workspace=? AND job_id=? AND status=?",
                                 (new, workspace, job_id, expected))
            _check(changed.rowcount == 1)
