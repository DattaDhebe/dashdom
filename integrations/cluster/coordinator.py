"""One coordinator per revision. Trusted operators supply worker command vectors.
No listener, command interpolation, credentials or network client in this module.
"""
import asyncio
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
import sys

if __package__:
    from .scheduler import Scheduler, SchedulerError
    from .worker import binding, origins
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from scheduler import Scheduler, SchedulerError
    from worker import binding, origins

MAX_REPLY = 65536
FAILED = b'{"ok":false}'


@dataclass(frozen=True)
class Endpoint:
    """A trusted local executable, or the host's authenticated transport client."""
    workspace: str
    command: tuple[str, ...]

    def __post_init__(self):
        if (type(self.workspace) is not str or type(self.command) is not tuple
                or not 1 <= len(self.command) <= 32
                or not all(type(s) is str and 0 < len(s) <= 4096 and s.isprintable()
                           for s in self.command)
                or not os.path.isabs(self.command[0])):
            raise ValueError("Invalid operator command")


async def _exchange(command, request, seconds):
    """Send one alias and bound the entire reply including trailing output."""
    proc = None
    try:
        async with asyncio.timeout(seconds):
            proc = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=MAX_REPLY + 2)
            proc.stdin.write(request + b"\n")
            await proc.stdin.drain()
            proc.stdin.close()
            raw = bytearray()
            while True:
                block = await proc.stdout.read(min(8192, MAX_REPLY + 3 - len(raw)))
                if not block:
                    break
                raw.extend(block)
                if len(raw) > MAX_REPLY + 2:
                    return None
            if await proc.wait() != 0:
                return None
            line = bytes(raw).removesuffix(b"\n").removesuffix(b"\r")
            if not line or b"\n" in line or len(line) > MAX_REPLY:
                return None
            return line
    except (TimeoutError, OSError):
        # Delivery could have succeeded. Keep the slot occupied until expiry.
        return None
    finally:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                async with asyncio.timeout(2):
                    # Reap a chatty process without accumulating output.
                    while await proc.stdout.read(8192):
                        pass
                    await proc.wait()
            except (TimeoutError, OSError):
                pass


class Coordinator:
    """A bounded run of independent, operator-approved static reads.

    Actor identity comes from the embedding host. Do not forward client-supplied
    workspace, actor, or command metadata without authenticating the caller.
    """

    def __init__(self, *, revision, workspaces, endpoints, timeout_ms=15000,
                 concurrency=4, journal=None, recover_after_stop=None, **limits):
        if (type(timeout_ms) is not int or not 1000 <= timeout_ms <= 30000
                or type(concurrency) is not int or not 1 <= concurrency <= 64
                or type(workspaces) is not dict or type(endpoints) is not dict
                or not all(type(endpoint) is Endpoint for endpoint in endpoints.values())):
            raise ValueError("Invalid coordinator configuration")
        self._revision = revision
        self._endpoints = OrderedDict(endpoints)
        self._bindings = {}
        spaces = {}
        for name, spec in workspaces.items():
            if type(spec) is not dict or set(spec) != {"resources", "roles", "quota", "active"}:
                raise ValueError("Invalid workspace")
            config = dict(spec)
            resources = config.pop("resources")
            self._bindings[name] = binding(name, revision, resources)
            spaces[name] = dict(config, origins=origins(resources))
        self._timeout = timeout_ms
        self._concurrency = concurrency
        self._running = False
        self._queue = Scheduler(revision=revision, workspaces=spaces,
                                workers={k: v.workspace for k, v in self._endpoints.items()},
                                concurrency=concurrency,
                                lease_seconds=ceil(timeout_ms / 1000) + 15,
                                max_reply_bytes=MAX_REPLY, **limits)
        if journal is not None:
            # The worker binding includes the per-run revision. For recovery
            # pin the full approved resource map and admission policy instead.
            if __package__:
                from .journal import Journal
            else:
                from journal import Journal
            policy = dict(workspaces=workspaces, capacity=self._queue._capacity,
                          max_jobs=self._queue._max_jobs)
            fingerprint = sha256(json.dumps(policy, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            self._queue._attach_journal(Journal(journal, revision, fingerprint, recover_after_stop))
        elif recover_after_stop is not None:
            raise SchedulerError("journal_error")

    def submit(self, workspace, actor, job_id, revision, slot):
        return self._queue.submit(workspace, actor, job_id, revision, slot)

    def get(self, workspace, actor, job_id):
        return self._queue.get(workspace, actor, job_id)

    def stats(self, workspace, actor):
        return self._queue.stats(workspace, actor)

    def audit(self, workspace, actor):
        return self._queue.audit(workspace, actor)

    def cancel(self, workspace, actor, job_id):
        return self._queue.cancel(workspace, actor, job_id)

    def expire(self):
        return self._queue.expire()

    async def _send(self, worker, claim):
        workspace = claim["workspace"]
        payload = dict(workspace=workspace, revision=self._revision, slot=claim["slot"],
                       binding=self._bindings[workspace], timeout_ms=self._timeout)
        data = json.dumps(payload, separators=(",", ":")).encode("ascii")
        args = (worker, self._revision, claim["id"], claim["lease"])
        raw = await _exchange(self._endpoints[worker].command, data, self._timeout / 1000 + 5)
        if raw is None:
            return "unconfirmed"
        try:
            if raw == FAILED:
                return self._queue.fail(*args)["status"]
            return self._queue.complete(*args, raw)["status"]
        except SchedulerError as exc:
            if exc.code in {"invalid_reply", "reply_too_large"}:
                return "failed"
            if exc.code == "stale_lease":
                return "unconfirmed"
            raise

    async def dispatch(self, *, max_claims=256):
        """Dispatch up to a bounded number of eligible jobs. Never retry a claim."""
        if type(max_claims) is not int or not 1 <= max_claims <= 1024:
            raise ValueError("Invalid dispatch budget")
        if self._running:
            raise RuntimeError("Dispatch is already active")
        self._running = True
        active = set()
        totals = dict(claimed=0, done=0, failed=0, unconfirmed=0)
        try:
            while True:
                self._queue.expire()
                for worker in tuple(self._endpoints):
                    if len(active) >= self._concurrency or totals["claimed"] >= max_claims:
                        break
                    claim = self._queue.pull(worker, self._revision)
                    if claim:
                        # Only a claim spends a turn. A blocked origin can be
                        # eligible again after another endpoint finishes.
                        self._endpoints.move_to_end(worker)
                        totals["claimed"] += 1
                        active.add(asyncio.create_task(self._send(worker, claim)))
                if not active:
                    return totals
                done, active = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
                for status in await asyncio.gather(*done):
                    totals[status] += 1
        finally:
            for task in active:
                task.cancel()
            if active:
                await asyncio.gather(*active, return_exceptions=True)
            self._running = False
