"""Offline restarts of the optional SQLite coordinator. No browser or network."""
import asyncio
from contextlib import chdir
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import coordinator
from coordinator import Coordinator, Endpoint, SchedulerError
from worker import binding


SPACES = {
    name: dict(resources={"guide": f"https://{name}.example.org/private-guide",
                          "faq": f"https://{name}.example.org/private-faq"},
               roles={"sam": "reader", "pat": "reader", "viewer": "viewer"}, quota=5, active=2)
    for name in ("team", "west")
}
OK = json.dumps({"ok": True, "results": [{"id": 1, "data": dict(
    status=200, title="Private page title", text="Private result body", limited=False)}]}).encode()


def create(revision, **options):
    config = dict(workspaces=SPACES, capacity=8, max_jobs=10, concurrency=1)
    config.update(options)
    command = (sys.executable, "-I", "-B", "-c", "raise SystemExit(99)")
    return Coordinator(revision=revision, endpoints={n: Endpoint(n, command) for n in SPACES}, **config)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.path = self.folder / "queue.sqlite"

    def restart(self, previous="first", revision="next", **options):
        return create(revision, journal=self.path, recover_after_stop=previous, **options)

    def dispatch(self, queue, *replies):
        with patch.object(coordinator, "_exchange", side_effect=replies) as exchange:
            counts = asyncio.run(queue.dispatch())
        self.assertEqual(counts["claimed"], len(replies))
        self.assertEqual(exchange.await_count, len(replies))
        return [json.loads(call.args[1]) for call in exchange.await_args_list]

    def check_storage(self):
        self.assertTrue(self.path.read_bytes().startswith(b"SQLite format 3"))
        for file in self.folder.iterdir():
            raw = file.read_bytes()
            for value in (b"example.org", b"private-guide", b"private-faq",
                          b"Private page title", b"Private result body"):
                self.assertNotIn(value, raw)

    def test_journal_is_opt_in(self):
        with chdir(self.folder):
            create("first").submit("team", "sam", "job", "first", "guide")
            self.assertEqual(list(self.folder.iterdir()), [])
            with self.assertRaises(ValueError):
                create("next", recover_after_stop="first")
            with self.assertRaises(ValueError):
                create("first", journal=Path(self.path.name))

    def test_only_pending_jobs_run_again_and_bodies_stay_in_memory(self):
        queue = create("first", journal=self.path)
        queue.submit("team", "sam", "done", "first", "guide")
        queue.submit("team", "sam", "error", "first", "faq")
        queue.submit("team", "sam", "unknown", "first", "guide")
        queue.submit("team", "sam", "dropped", "first", "faq")
        queue.cancel("team", "sam", "dropped")
        self.dispatch(queue, OK, coordinator.FAILED, None)
        self.assertIn("reply", queue.get("team", "sam", "done"))
        # The same identifier in a different workspace is independent.
        queue.submit("west", "sam", "done", "first", "faq")
        del queue
        self.check_storage()
        queue = self.restart()
        for job, slot, state in (("done", "guide", "done"), ("error", "faq", "failed"),
                                 ("unknown", "guide", "lost"), ("dropped", "faq", "cancelled")):
            self.assertEqual(queue.get("team", "sam", job), dict(id=job, revision="next", status=state))
            self.assertEqual(queue.submit("team", "sam", job, "next", slot)["status"], state)
        for actor, slot in (("pat", "guide"), ("sam", "faq")):
            with self.assertRaisesRegex(SchedulerError, "conflict"):
                queue.submit("team", actor, "done", "next", slot)
        self.assertEqual(queue.submit("west", "sam", "done", "next", "faq")["status"], "pending")
        self.assertEqual(queue.stats("team", "sam")["retained"], 0)
        request, = self.dispatch(queue, OK)
        self.assertEqual(request["workspace"], "west")
        self.assertEqual(request["revision"], "next")
        self.assertEqual(request["slot"], "faq")
        self.assertEqual(request["binding"], binding("west", "next", SPACES["west"]["resources"]))
        self.assertNotIn("reply", queue.get("west", "viewer", "done"))
        self.assertEqual(queue.get("west", "sam", "done")["reply"], json.loads(OK))
        del queue
        self.check_storage()
        queue = self.restart("next", "third")
        self.assertEqual(queue.get("west", "sam", "done")["status"], "done")
        self.assertNotIn("reply", queue.get("west", "sam", "done"))
        self.dispatch(queue)

    def test_abrupt_exit_at_transport_boundary_never_replays_claim(self):
        child = """
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from test_recovery import create, coordinator
async def stop(command, request, seconds):
    if json.loads(request)["slot"] == "guide":
        os._exit(73)
    raise AssertionError("unexpected first claim")
coordinator._exchange = stop
queue = create("first", journal=Path(sys.argv[2]))
queue.submit("team", "sam", "uncertain", "first", "guide")
queue.submit("team", "sam", "pending", "first", "faq")
asyncio.run(queue.dispatch())
"""
        result = subprocess.run([sys.executable, "-I", "-B", "-c", child, str(HERE), str(self.path)],
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 73, result.stderr)
        queue = self.restart()
        self.assertEqual(queue.get("team", "sam", "uncertain")["status"], "lost")
        self.assertEqual(queue.get("team", "sam", "pending")["status"], "pending")
        request, = self.dispatch(queue, OK)
        self.assertEqual(request["slot"], "faq")
        self.assertEqual(queue.get("team", "sam", "pending")["status"], "done")
        self.dispatch(queue)

    def test_recovery_keeps_admission_counts_and_order_within_origin(self):
        queue = create("first", journal=self.path)
        for i in range(8):
            queue.submit("team", "sam", f"past{i}", "first", "guide")
            queue.cancel("team", "sam", f"past{i}")
        queue.submit("team", "sam", "z", "first", "faq")
        queue.submit("team", "sam", "a", "first", "guide")
        del queue
        queue = self.restart()
        counts = queue.stats("team", "sam")
        self.assertEqual((counts["submitted"], counts["cancelled"], counts["queued"]), (10, 8, 2))
        with self.assertRaisesRegex(SchedulerError, "revision_full"):
            queue.submit("west", "sam", "extra", "next", "guide")
        self.assertEqual(queue.submit("team", "sam", "past0", "next", "guide")["status"], "cancelled")
        calls = self.dispatch(queue, OK, OK)
        self.assertEqual([call["slot"] for call in calls], ["faq", "guide"])

    def test_stale_coordinator_cannot_send_a_pending_job_after_handoff(self):
        stale = create("first", journal=self.path)
        stale.submit("team", "sam", "job", "first", "guide")
        current = self.restart()
        with self.assertRaisesRegex(SchedulerError, "journal_error"):
            stale.cancel("team", "sam", "job")
        with patch.object(coordinator, "_exchange") as exchange:
            with self.assertRaisesRegex(SchedulerError, "journal_error"):
                asyncio.run(stale.dispatch())
            exchange.assert_not_called()
        self.assertEqual(current.get("team", "sam", "job")["status"], "pending")
        self.dispatch(current, OK)

    def test_rejected_recovery_preserves_the_last_good_revision(self):
        queue = create("first", journal=self.path)
        queue.submit("team", "sam", "job", "first", "guide")
        del queue
        with self.assertRaises((ValueError, FileExistsError)):
            create("next", journal=self.path)
        for options in ({"previous": "wrong"}, {"revision": "first"}, {"capacity": 9}, {"max_jobs": 11}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.restart(**options)
        for section, key, value in (("resources", "guide", "https://team.example.org/different"),
                                    ("roles", "sam", "admin"), (None, "quota", 4), (None, "active", 1)):
            spaces = deepcopy(SPACES)
            entry = spaces["team"] if section is None else spaces["team"][section]
            entry[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.restart(workspaces=spaces)
        queue = self.restart()
        with self.assertRaisesRegex(SchedulerError, "wrong_revision"):
            queue.submit("team", "sam", "job", "first", "guide")
        self.dispatch(queue, OK)
        del queue
        with self.assertRaises(ValueError):
            self.restart("next", "first")
        self.dispatch(self.restart("next", "third"))


if __name__ == "__main__":
    unittest.main()
