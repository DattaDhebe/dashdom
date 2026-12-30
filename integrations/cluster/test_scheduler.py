"""Offline scheduler checks. Simulated slots never launch a process or contact a site."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import sys
from threading import Barrier
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scheduler import Scheduler, SchedulerError

REV = "catalog-42"
SPACE = {
    "origins": {"guide": "https://example.org", "intro": "https://EXAMPLE.org:443/",
                "table": "https://other.example.org"},
    "roles": {"agent": "reader", "other": "reader", "reviewer": "viewer", "operator": "admin"},
    "quota": 4, "active": 2,
}
WORKERS = {"first": "team", "second": "team"}


def pool(workspaces=None, workers=None, **options):
    return Scheduler(revision=REV, workspaces=workspaces or {"team": SPACE}, workers=workers or WORKERS,
                     **options)


def submit(scheduler, job="task", slot="guide", workspace="team", actor="agent"):
    return scheduler.submit(workspace, actor, job, REV, slot)


def args(worker, task):
    return worker, task["revision"], task["id"], task["lease"]


def reply(**updates):
    data = dict(status=200, title="Private title", text="Private answer", limited=False)
    data.update(updates)
    return json.dumps({"ok": True, "results": [{"id": 1, "data": data}]}, ensure_ascii=False).encode()


class SchedulerTests(unittest.TestCase):
    def error(self, code, operation, *parameters):
        with self.assertRaises(SchedulerError) as caught:
            operation(*parameters)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), code)

    def test_host_settings_are_exact_and_copied(self):
        for bad in ("http://example.org", "https://example.org/path", "https://example.org?",
                    "https://*.example.org", "https://example.org:0", "https://user@example.org",
                    "https://127.0.0.1", "https://[::1]", "https://example.org."):
            with self.subTest(origin=bad):
                self.error("invalid_config", pool, {"team": dict(SPACE, origins={"guide": bad})})
        for options in ({"capacity": True}, {"lease_seconds": 0}, {"max_jobs": 10},
                        {"concurrency": False}, {"concurrency": 0}, {"concurrency": 1025},
                        {"max_retained_bytes": 1}, {"per_origin": 300}, {"retention_seconds": 0}):
            with self.subTest(options=options), self.assertRaises(SchedulerError):
                pool(**options)
        host, workers = deepcopy(SPACE), dict(WORKERS)
        s = pool({"team": host}, workers)
        host["roles"]["reviewer"] = "admin"
        host["origins"]["another"] = "https://example.org"
        workers["third"] = "team"
        self.error("forbidden", submit, s, "job", "guide", "team", "reviewer")
        self.error("forbidden", s.pull, "third", REV)
        for slot in ("another", "https://example.org", "../file", {"slot": "guide"}, "click"):
            self.error("invalid_job", submit, s, "job", slot)
        self.error("wrong_revision", s.submit, "team", "agent", "job", "old", "guide")
        self.error("wrong_revision", s.pull, "first", "old")
        self.assertIsNone(s.pull("first", REV))

    def test_global_origin_limit_and_fair_alias_queues(self):
        s = pool({"team": SPACE, "other": SPACE}, dict(WORKERS, third="other"))
        submit(s, "a")
        submit(s, "b", "intro")
        submit(s, "c", "table")
        submit(s, "a", "intro", "other")
        first = s.pull("first", REV)
        self.assertEqual(first["id"], "a")
        self.assertNotIn("example", json.dumps(first))
        self.assertIsNone(s.pull("first", REV))
        self.assertIsNone(s.pull("third", REV))  # Same origin in a different workspace.
        second = s.pull("second", REV)
        self.assertEqual(second["id"], "c")
        self.assertEqual(s.fail(*args("first", first))["status"], "failed")
        third = s.pull("third", REV)
        self.assertEqual(third["id"], "a")
        self.assertEqual(third["workspace"], "other")
        self.assertIsNone(s.pull("first", REV))
        s.fail(*args("third", third))
        self.assertEqual(s.pull("first", REV)["id"], "b")

    def test_rotation_with_one_worker_and_workspace_quota(self):
        s = pool({"team": dict(SPACE, quota=3, active=1)})
        for name, slot in (("a", "guide"), ("b", "intro"), ("c", "table")):
            submit(s, name, slot)
        for expected in ("a", "c", "b"):
            claimed = s.pull("first", REV)
            self.assertEqual(claimed["id"], expected)
            self.assertIsNone(s.pull("second", REV))
            if expected == "a":
                self.error("quota", submit, s, "extra")
            s.fail(*args("first", claimed))

    def test_pending_cancellation_and_dedup_at_capacity(self):
        s = pool({"team": dict(SPACE, quota=2)}, capacity=2, max_jobs=2)
        submit(s, "a")
        submit(s, "b")
        self.assertEqual(submit(s, "a")["status"], "pending")
        self.error("conflict", submit, s, "a", "intro")
        self.error("conflict", submit, s, "a", "guide", "team", "other")
        self.error("not_found", s.cancel, "team", "other", "a")
        self.error("forbidden", s.cancel, "team", "reviewer", "a")
        self.assertEqual(s.cancel("team", "operator", "a")["status"], "cancelled")
        self.assertEqual(submit(s, "a")["status"], "cancelled")
        self.error("revision_full", submit, s, "new")
        job = s.pull("first", REV)
        self.assertEqual(job["id"], "b")
        self.error("not_pending", s.cancel, "team", "agent", "b")
        self.assertEqual(submit(s, "b")["status"], "running")
        self.assertEqual(s.stats("team", "agent")["duplicates"], 3)

    def test_lease_expires_once_and_late_reply_cannot_affect_next_job(self):
        now = 100
        s = pool(clock=lambda: now, lease_seconds=10)
        submit(s, "a")
        submit(s, "b")
        claim = s.pull("first", REV)
        old = args("first", claim)
        self.error("stale_lease", s.fail, *args("second", claim))
        self.error("wrong_revision", s.fail, "first", "old", "a", claim["lease"])
        self.error("stale_lease", s.fail, "first", REV, "a", "wrong")
        now = 109
        self.assertEqual(s.expire(), 0)
        now = 110
        self.assertEqual(s.expire(), 1)
        self.assertEqual(s.expire(), 0)
        self.assertEqual(submit(s, "a")["status"], "lost")
        fresh = s.pull("first", REV)
        self.assertEqual(fresh["id"], "b")
        self.error("stale_lease", s.complete, *old, reply())
        self.error("stale_lease", s.fail, "first", REV, "b", claim["lease"])
        self.assertEqual(s.complete(*args("first", fresh), reply())["status"], "done")
        self.error("stale_lease", s.complete, *args("first", fresh), reply())
        self.assertIsNone(s.pull("first", REV))
        self.assertEqual(s.stats("team", "agent")["lost"], 1)

    def test_result_visibility_expiry_does_not_expire_id_or_leak_into_stats(self):
        now = 1
        s = pool(clock=lambda: now, retention_seconds=5)
        submit(s)
        task = s.pull("first", REV)
        body = reply(text="Private answer \u6771\u4eac")
        s.complete(*args("first", task), body)
        result = s.get("team", "agent", "task")
        self.assertEqual(result["reply"], json.loads(body))
        result["reply"].clear()
        self.assertEqual(s.get("team", "operator", "task")["reply"], json.loads(body))
        self.error("not_found", s.get, "team", "other", "task")
        self.error("forbidden", s.stats, "unknown", "agent")
        self.assertNotIn("reply", s.get("team", "reviewer", "task"))
        counts = s.stats("team", "reviewer")
        self.assertTrue(all(type(n) is int for n in counts.values()))
        self.assertEqual(counts["retained_bytes"], len(body))
        for marker in ("team", "agent", "guide", "example.org", "Private", task["lease"]):
            self.assertNotIn(marker, json.dumps(counts))
        now += 5
        self.assertNotIn("reply", s.get("team", "agent", "task"))
        self.assertEqual(s.stats("team", "agent")["retained_bytes"], 0)
        self.assertEqual(submit(s)["status"], "done")
        self.assertIsNone(s.pull("first", REV))

    def test_global_retention_budget_is_partitioned_by_workspace(self):
        s = pool({"team": SPACE, "west": SPACE}, dict(WORKERS, third="west"),
                 max_reply_bytes=256, max_retained_bytes=512)
        for workspace, worker, job in (("west", "third", "one"), ("team", "first", "one"),
                                       ("team", "first", "two")):
            submit(s, job, "guide", workspace)
            s.complete(*args(worker, s.pull(worker, REV)), reply(text="x" * 100))
        self.assertIn("reply", s.get("west", "agent", "one"))
        self.assertNotIn("reply", s.get("team", "agent", "one"))
        self.assertIn("reply", s.get("team", "agent", "two"))
        self.assertEqual(s.stats("team", "operator")["evicted"], 1)

    def test_audit_is_opt_in_and_admin_only(self):
        for bad in (-1, True, 1.5, 257):
            with self.subTest(capacity=bad), self.assertRaises(SchedulerError):
                pool(audit_capacity=bad)
        for capacity in (0, 256):
            s = pool(audit_capacity=capacity) if capacity else pool()
            submit(s)
            for actor in ("agent", "reviewer", "unknown", "first"):
                self.error("forbidden", s.audit, "team", actor)
            self.error("forbidden", s.audit, "unknown", "operator")
            events = [dict(sequence=1, transition="submitted", queued=1, active=0, retained=0)]
            self.assertEqual(s.audit("team", "operator"),
                             dict(capacity=capacity, dropped=0, events=events if capacity else []))
            self.assertNotIn("events", s.stats("team", "operator"))

    def test_audit_rotates_locally_and_returns_detached_snapshots(self):
        west = dict(SPACE, roles={"agent": "reader", "manager": "admin"})
        s = pool({"team": SPACE, "west": west}, dict(WORKERS, third="west"), audit_capacity=2)
        submit(s, workspace="west")
        self.error("forbidden", s.audit, "west", "operator")
        for i in range(10):
            submit(s, f"job{i}")
            s.cancel("team", "agent", f"job{i}")
        snapshot = s.audit("team", "operator")
        self.assertEqual(snapshot, dict(capacity=2, dropped=18, events=[
            dict(sequence=19, transition="submitted", queued=1, active=0, retained=0),
            dict(sequence=20, transition="cancelled", queued=0, active=0, retained=0),
        ]))
        snapshot["events"][0].clear()
        snapshot["events"].pop()
        self.assertEqual([e["sequence"] for e in s.audit("team", "operator")["events"]], [19, 20])
        self.assertEqual(s.audit("west", "manager"), dict(capacity=2, dropped=0, events=[
            dict(sequence=1, transition="submitted", queued=1, active=0, retained=0),
        ]))

    def test_audit_records_only_counts_and_fixed_transitions(self):
        now = 100
        s = pool({"team": dict(SPACE, quota=1, active=1)}, clock=lambda: now,
                 retention_seconds=5, lease_seconds=3, audit_capacity=32)
        for job in ("sensitive", "replacement"):
            submit(s, job)
            submit(s, job)  # A duplicate and a rejection do not create new transitions.
            self.error("quota", submit, s, "excess")
            task = s.pull("first", REV)
            s.complete(*args("first", task), reply())
        submit(s, "bad")
        self.error("invalid_reply", s.complete, *args("first", s.pull("first", REV)), b"private")
        submit(s, "stopped")
        s.fail(*args("first", s.pull("first", REV)))
        submit(s, "late")
        late = s.pull("first", REV)
        now += 5
        snapshot = s.audit("team", "operator")
        self.error("stale_lease", s.complete, *args("first", late), reply())
        self.assertEqual(snapshot, s.audit("team", "operator"))
        expected = [
            ("submitted", 1, 0, 0), ("claimed", 0, 1, 0), ("done", 0, 0, 1),
            ("submitted", 1, 0, 1), ("claimed", 0, 1, 1), ("evicted", 0, 1, 0), ("done", 0, 0, 1),
            ("submitted", 1, 0, 1), ("claimed", 0, 1, 1), ("failed", 0, 0, 1),
            ("submitted", 1, 0, 1), ("claimed", 0, 1, 1), ("failed", 0, 0, 1),
            ("submitted", 1, 0, 1), ("claimed", 0, 1, 1), ("lost", 0, 0, 1), ("expired", 0, 0, 0),
        ]
        self.assertEqual(snapshot, dict(capacity=32, dropped=0, events=[
            dict(sequence=i, transition=t, queued=q, active=a, retained=r)
            for i, (t, q, a, r) in enumerate(expected, 1)
        ]))
        for marker in ("sensitive", REV, "team", "agent", "first", "guide", "example.org",
                       task["lease"], late["lease"], "Private", "private"):
            self.assertNotIn(marker, json.dumps(snapshot))

    def test_invalid_completion_is_terminal(self):
        invalid = [b"\xff", b"[" * 1500, b"{}", reply() + b"{}", reply(url="private"), reply(status=403),
                   reply(limited=1), reply(title="x" * 513), reply(text="x" * 4001), reply(text=None),
                   reply().replace(b'"id": 1', b'"id": true'), reply().replace(b'"ok"', b'"ok": true, "ok"'),
                   reply().replace(b"Private", b"\\udfff"), b"x" * 8193]
        s = pool(max_reply_bytes=8192)
        for i, body in enumerate(invalid):
            job = f"job{i}"
            submit(s, job)
            claim = args("first", s.pull("first", REV))
            code = "reply_too_large" if len(body) > 8192 else "invalid_reply"
            self.error(code, s.complete, *claim, body)
            self.assertEqual(submit(s, job)["status"], "failed")
            self.error("stale_lease", s.complete, *claim, reply())
        self.assertEqual(s.stats("team", "operator")["failed"], len(invalid))
        self.assertIsNone(s.pull("first", REV))

    def test_competing_pulls_make_one_atomic_claim(self):
        s = pool()
        submit(s)
        gate = Barrier(2, timeout=5)

        def pull(worker):
            gate.wait()
            return s.pull(worker, REV)

        with ThreadPoolExecutor(max_workers=2) as executor:
            claimed = list(executor.map(pull, WORKERS))
        self.assertEqual(sum(job is not None for job in claimed), 1)
        self.assertEqual(s.stats("team", "agent")["active"], 1)

    def test_global_concurrency_releases_on_confirmed_failure(self):
        s = pool(concurrency=1)
        submit(s, "a")
        submit(s, "b", "table")
        first = s.pull("first", REV)
        self.assertIsNone(s.pull("second", REV))
        s.fail(*args("first", first))
        self.assertEqual(s.pull("second", REV)["id"], "b")

    def test_simulated_500_concurrent_slots(self):
        """Logical claims only. No browser processes or measured throughput."""
        n = 500
        workers = {f"worker{i}": "team" for i in range(n)}
        s = pool({"team": dict(SPACE, quota=n, active=n)}, workers, capacity=n, per_origin=n,
                 clock=lambda: 0)
        for i in range(n):
            submit(s, f"job{i}")
        self.error("full", submit, s, "overflow")
        leases = [args(worker, s.pull(worker, REV)) for worker in workers]
        self.assertEqual([task[2] for task in leases], [f"job{i}" for i in range(n)])
        self.assertEqual(s.stats("team", "operator")["active"], 500)
        self.error("full", submit, s, "overflow")
        body = reply()
        for claim in reversed(leases):
            s.complete(*claim, body)
        counts = s.stats("team", "operator")
        self.assertEqual((counts["done"], counts["active"], counts["queued"]), (500, 0, 0))
        self.assertEqual(counts["retained_bytes"], 500 * len(body))


if __name__ == "__main__":
    unittest.main()
