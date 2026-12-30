"""Exercise the coordinator over real offline child pipes and controlled clocks."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import coordinator
from coordinator import Coordinator, Endpoint, SchedulerError
from worker import binding

REV = "guide-3"
RESOURCES = {"guide": "https://example.org/doc", "faq": "https://support.example.org/help"}
SPACE = dict(resources=RESOURCES, roles={"agent": "reader", "review": "viewer"}, quota=4, active=2)
OK = {"ok": True, "results": [{"id": 1, "data": dict(status=200, title="Guide", text="Body", limited=False)}]}
PREFIX = "import json,sys,time;request=json.loads(sys.stdin.buffer.read());"


def child(program):
    return (sys.executable, "-I", "-B", "-c", PREFIX + program)


def pool(program, **options):
    return Coordinator(revision=REV, workspaces={"team": SPACE},
                       endpoints={"node": Endpoint("team", child(program))}, **options)


def submit(c, name="task", slot="guide"):
    return c.submit("team", "agent", name, REV, slot)


def get(c):
    return c.get("team", "agent", "task")


class CoordinatorTests(unittest.IsolatedAsyncioTestCase):
    def test_host_config(self):
        for bad in [("worker",), (sys.executable, "a\nb"), [], (), (sys.executable,) * 33]:
            with self.subTest(command=bad), self.assertRaises(ValueError):
                Endpoint("team", bad)
        for limits in [{"timeout_ms": False}, {"timeout_ms": 0}, {"concurrency": 65}, {"concurrency": 0}]:
            with self.assertRaises(ValueError):
                pool("pass", **limits)

    async def test_exact_request_and_response(self):
        expected = dict(slot="guide", workspace="team", revision=REV,
                        binding=binding("team", REV, RESOURCES), timeout_ms=2500)
        c = pool(f"assert request=={expected!r};print(json.dumps({OK!r}))", timeout_ms=2500)
        submit(c)
        self.assertEqual(await c.dispatch(), dict(claimed=1, done=1, failed=0, unconfirmed=0))
        self.assertEqual(get(c)["reply"], OK)
        self.assertNotIn("reply", c.get("team", "review", "task"))
        self.assertEqual(submit(c)["status"], "done")
        self.assertEqual((await c.dispatch())["claimed"], 0)
        self.assertEqual(c.stats("team", "agent")["duplicates"], 1)
        with self.assertRaises(SchedulerError):
            c.submit("team", "review", "read", REV, "guide")
        submit(c, "other")
        c.cancel("team", "agent", "other")
        self.assertEqual((await c.dispatch())["claimed"], 0)

    async def test_confirmed_failures(self):
        for output in ('{"ok":false}', '{}', '{"ok":true,"detail":"private"}'):
            with self.subTest(output=output):
                c = pool(f"print({output!r})")
                submit(c)
                self.assertEqual((await c.dispatch())["failed"], 1)
                self.assertEqual(get(c), dict(id="task", revision=REV, status="failed"))
                self.assertEqual((await c.dispatch())["claimed"], 0)

    async def test_unconfirmed_exit_holds_slot_and_is_not_retried(self):
        now = 0
        c = pool(f"print(json.dumps({OK!r}));sys.exit(2)", clock=lambda: now)
        submit(c)
        submit(c, "next")
        result = await c.dispatch()
        self.assertEqual(result, dict(claimed=1, done=0, failed=0, unconfirmed=1))
        self.assertEqual(get(c)["status"], "running")
        self.assertEqual((await c.dispatch())["claimed"], 0)
        now += 30
        self.assertEqual(c.expire(), 1)
        self.assertEqual(submit(c)["status"], "lost")
        self.assertEqual((await c.dispatch())["claimed"], 1)

    async def test_unconfirmed_lease_holds_global_slot_across_dispatches(self):
        now = 0
        contacts = []

        async def exchange(command, request, seconds):
            workspace = json.loads(request)["workspace"]
            contacts.append(workspace)
            return None if workspace == "team" else json.dumps(OK).encode()

        endpoints = {n: Endpoint(n, child("pass")) for n in ("team", "west")}
        c = Coordinator(revision=REV, workspaces=dict.fromkeys(endpoints, SPACE), endpoints=endpoints,
                        concurrency=1, clock=lambda: now)
        submit(c)
        c.submit("west", "agent", "next", REV, "faq")  # Different origin and workspace.
        with patch.object(coordinator, "_exchange", exchange):
            self.assertEqual(await c.dispatch(), dict(claimed=1, done=0, failed=0, unconfirmed=1))
            now = 29
            self.assertEqual((await c.dispatch())["claimed"], 0)
            self.assertEqual(contacts, ["team"])
            self.assertEqual(c.get("west", "agent", "next")["status"], "pending")
            now = 30
            self.assertEqual((await c.dispatch())["done"], 1)
        self.assertEqual(contacts, ["team", "west"])
        self.assertEqual(get(c)["status"], "lost")

    async def test_cancelled_dispatch_reserves_only_its_claimed_slot(self):
        started = asyncio.Event()
        observed = []
        endpoints = {"one": Endpoint("team", child("pass")),
                     "two": Endpoint("west", child("pass")), "three": Endpoint("west", child("pass"))}
        c = Coordinator(revision=REV, workspaces={"team": SPACE, "west": SPACE}, endpoints=endpoints,
                        concurrency=2, per_origin=2, clock=lambda: 0)

        async def exchange(command, request, seconds):
            if json.loads(request)["workspace"] == "team":
                started.set()
                await asyncio.Future()
            observed.append(sum(c.stats(w, "agent")["active"] for w in ("team", "west")))
            return json.dumps(OK).encode()

        submit(c)
        with patch.object(coordinator, "_exchange", exchange):
            run = asyncio.create_task(c.dispatch())
            await asyncio.wait_for(started.wait(), timeout=5)
            run.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await run
            for job in ("second", "third"):
                c.submit("west", "agent", job, REV, "faq")
            self.assertEqual((await c.dispatch())["done"], 2)
        self.assertEqual(observed, [2, 2])
        self.assertEqual(get(c)["status"], "running")

    async def test_malformed_transport_and_timeout(self):
        for program in ("pass", "print('a');print('b')", "print('x'*1000000)", "sys.exit(1)"):
            with self.subTest(program=program):
                self.assertIsNone(await coordinator._exchange(child(program), b"{}", 5))
        self.assertIsNone(await coordinator._exchange(child("time.sleep(60)"), b"{}", .2))

    async def test_real_worker_rejects_configuration_drift_before_reading(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder, "slots.json")
            config.write_text(json.dumps(dict(workspace="team", revision=REV,
                                               resources={"guide": "https://other.example.org"})))
            command = (sys.executable, "-I", "-B", str(HERE / "worker.py"), "--binary", sys.executable,
                       "--config", str(config))
            c = Coordinator(revision=REV, workspaces={"team": SPACE},
                            endpoints={"node": Endpoint("team", command)})
            submit(c)
            self.assertEqual((await c.dispatch())["failed"], 1)
            self.assertEqual(get(c)["status"], "failed")

    async def test_rotation_and_dispatch_budget(self):
        endpoints = {n: Endpoint(n, child(f"assert request['workspace']=={n!r};print(json.dumps({OK!r}))"))
                     for n in ("team", "west")}
        c = Coordinator(revision=REV, workspaces=dict.fromkeys(endpoints, SPACE),
                        endpoints=endpoints, concurrency=1)
        submit(c)
        submit(c, "other")
        c.submit("west", "agent", "task", REV, "guide")
        for _ in range(2):
            self.assertEqual((await c.dispatch(max_claims=1))["done"], 1)
        self.assertEqual(c.get("west", "agent", "task")["status"], "done")
        self.assertEqual(c.get("team", "agent", "other")["status"], "pending")
        with self.assertRaises(ValueError):
            await c.dispatch(max_claims=True)

    async def test_rotation_when_workspaces_share_a_saturated_origin(self):
        seen = []

        async def reply(command, request, seconds):
            seen.append(json.loads(request)["workspace"])
            return json.dumps(OK).encode()

        for names in (("team", "west"), ("team", "west", "east")):
            with self.subTest(names=names), patch.object(coordinator, "_exchange", reply):
                seen.clear()
                endpoints = {n: Endpoint(n, child("pass")) for n in names}
                c = Coordinator(revision=REV, workspaces=dict.fromkeys(endpoints, SPACE),
                                endpoints=endpoints, concurrency=2, per_origin=1)
                submit(c)
                submit(c, "other")
                c.submit("west", "agent", "task", REV, "guide")
                if "east" in names:
                    c.submit("east", "agent", "task", REV, "faq")
                self.assertEqual((await c.dispatch())["done"], len(names) + 1)
                self.assertEqual([n for n in seen if n != "east"], ["team", "west", "team"])

    async def test_parallel_claims_and_cancel(self):
        now = 0
        gate = asyncio.Event()
        seen = []

        async def hold(command, request, seconds):
            seen.append(json.loads(request)["slot"])
            if len(seen) == 2:
                gate.set()
            await asyncio.Future()

        c = Coordinator(revision=REV, workspaces={"team": SPACE}, clock=lambda: now,
                        endpoints=dict.fromkeys(("one", "two"), Endpoint("team", child("pass"))))
        submit(c)
        submit(c, "other", "faq")
        with patch.object(coordinator, "_exchange", hold):
            run = asyncio.create_task(c.dispatch())
            await asyncio.wait_for(gate.wait(), timeout=5)
            with self.assertRaises(RuntimeError):
                await c.dispatch()
            run.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await run
        self.assertEqual(set(seen), {"guide", "faq"})
        self.assertEqual((await c.dispatch())["claimed"], 0)
        now += 31
        self.assertEqual(c.expire(), 2)
        self.assertEqual(c.stats("team", "agent")["lost"], 2)


if __name__ == "__main__":
    unittest.main()
