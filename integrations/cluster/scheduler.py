"""In-memory coordination for one immutable revision of approved static reads.

The host authenticates actors and workers, pins the alias map on both sides,
and enforces a worker execution deadline within the lease. Pulling is a claim,
even when its response is lost. No claimed job returns to the queue. A lease
expiry records uncertainty, without proving that a remote process exited.

Reply bodies expire on access or explicit expire(). Job IDs do not expire.
After max_jobs admissions, drain and start a new run. The coordinator can
attach a durable admission journal. Never restart with the same revision.
"""
from collections import Counter, OrderedDict, deque
from dataclasses import dataclass
from ipaddress import ip_address
import json
import re
from secrets import token_hex
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

__all__ = ["Scheduler", "SchedulerError"]


class SchedulerError(ValueError):
    """A fixed diagnostic code safe to return without task or worker details."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(ok, code="invalid_config"):
    if not ok:
        raise SchedulerError(code)


def _bounded(n, low, high):
    _require(type(n) is int and low <= n <= high)
    return n


def _name(s):
    return type(s) is str and bool(re.fullmatch("[a-z][a-z0-9_-]{0,31}", s))


def _names(mapping, maximum=64):
    _require(type(mapping) is dict and 1 <= len(mapping) <= maximum and all(map(_name, mapping)))


def _origin(value):
    """Canonical scheduling key only. The worker still checks every destination."""
    _require(type(value) is str and 0 < len(value) <= 2048 and value.isascii()
             and not re.search(r"[\s\x00-\x1f\x7f@%?#\\]", value))
    try:
        url = urlsplit(value)
        host, port = url.hostname, url.port
    except ValueError:
        raise SchedulerError("invalid_config") from None
    _require(url.scheme == "https" and host and url.path in ("", "/") and port != 0)
    authority = f"[{host}]" if ":" in host else host
    _require(url.netloc.lower() == authority + (f":{port}" if port is not None else ""))
    try:
        address = ip_address(host)
    except ValueError:
        _require(len(host) <= 253 and re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host))
    else:
        _require(address.is_global and not address.is_multicast)
        host = str(address)
    return host, port or 443


def _unique(pairs):
    data = dict(pairs)
    _require(len(data) == len(pairs), "invalid_reply")
    return data


def _validate_reply(raw, maximum):
    """One ReadWorkflow step projected to text, title, HTTP status and truncation."""
    _require(type(raw) is bytes, "invalid_reply")
    _require(len(raw) <= maximum, "reply_too_large")
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        _require(type(result) is dict and set(result) == {"ok", "results"} and result["ok"] is True
                 and type(result["results"]) is list and len(result["results"]) == 1, "invalid_reply")
        row = result["results"][0]
        _require(type(row) is dict and set(row) == {"id", "data"} and type(row["id"]) is int
                 and row["id"] == 1, "invalid_reply")
        data = row["data"]
        _require(type(data) is dict and set(data) == {"title", "text", "status", "limited"}
                 and type(data["status"]) is int and 200 <= data["status"] < 300
                 and type(data["limited"]) is bool, "invalid_reply")
        for key, limit in (("title", 512), ("text", 4000)):
            _require(type(data[key]) is str and len(data[key]) <= limit, "invalid_reply")
            data[key].encode("utf-8")  # Reject unpaired surrogates in escaped JSON.
    except (ValueError, RecursionError):
        raise SchedulerError("invalid_reply") from None


@dataclass(slots=True)
class _Job:
    id: str
    actor: str
    slot: str
    origin: tuple
    status: str = "pending"
    lease: str | None = None
    expires: float = 0
    reply: bytes | None = None


class _Workspace:
    def __init__(self, config, capacity, audit_capacity):
        _require(type(config) is dict and set(config) == {"origins", "roles", "quota", "active"})
        _names(config["origins"])
        _names(config["roles"])
        self.origins = {slot: _origin(origin) for slot, origin in config["origins"].items()}
        self.roles = dict(config["roles"])
        _require(all(role in ("admin", "reader", "viewer") for role in self.roles.values()))
        self.quota = _bounded(config["quota"], 1, capacity)
        self.active = _bounded(config["active"], 1, self.quota)
        self.jobs = {}
        self.pending = OrderedDict()
        self.retained = OrderedDict()
        self.counts = dict.fromkeys(("submitted", "duplicates", "queued", "active", "done", "failed",
                                    "cancelled", "lost", "retained_bytes", "expired", "evicted"), 0)
        self.events = deque(maxlen=audit_capacity) if audit_capacity else None
        self.sequence = 0

    def record(self, transition):
        if self.events is not None:
            self.sequence += 1
            self.events.append(dict(sequence=self.sequence, transition=transition,
                                    queued=self.counts["queued"], active=self.counts["active"],
                                    retained=len(self.retained)))

    def remove_reply(self, reason):
        _, job = self.retained.popitem(last=False)
        self.counts["retained_bytes"] -= len(job.reply)
        self.counts[reason] += 1
        job.reply = None
        self.record(reason)


class Scheduler:
    """One pull slot per worker identity. All admissions and claims are atomic.

    Each workspace config has origins mapping slot to exact HTTPS origin, roles
    mapping actor to reader, viewer or admin, quota for queued plus running jobs
    and active for running jobs. Workers map a trusted identity to one workspace.
    Concurrency caps unexpired leases across workspaces and defaults to capacity.
    The retained payload budget is split equally among workspaces. Each also
    stores at most quota bodies. Result access never extends the retention time.
    Set audit_capacity to 1–256 to retain that many recent count snapshots per
    workspace. Each admission creates at most four events over its lifetime.
    """

    def __init__(self, *, revision, workspaces, workers, capacity=256, per_origin=1, lease_seconds=90,
                 max_reply_bytes=65536, retention_seconds=300, max_jobs=4096,
                 max_retained_bytes=4 * 1024**2, audit_capacity=0, clock=monotonic, concurrency=None):
        _require(type(revision) is str and re.fullmatch("[A-Za-z0-9_-]{1,64}", revision) and callable(clock))
        _names(workspaces)
        _names(workers, 1024)
        self._capacity = _bounded(capacity, 1, 1024)
        self._concurrency = self._capacity if concurrency is None else _bounded(concurrency, 1, 1024)
        self._per_origin = _bounded(per_origin, 1, capacity)
        self._lease = _bounded(lease_seconds, 1, 3600)
        self._ttl = _bounded(retention_seconds, 1, 86400)
        self._maximum = _bounded(max_reply_bytes, 256, 262144)
        self._budget = _bounded(max_retained_bytes, self._maximum * len(workspaces), 16 * 1024**2) // len(workspaces)
        self._max_jobs = _bounded(max_jobs, capacity, 16384)
        audit_capacity = _bounded(audit_capacity, 0, 256)
        self._spaces = {k: _Workspace(v, capacity, audit_capacity) for k, v in workspaces.items()}
        self._workers = dict(workers)
        _require(all(_name(v) for v in workers.values()) and set(workers.values()) == set(workspaces))
        self._revision, self._clock = revision, clock
        self._lock = Lock()
        self._busy = Counter()
        self._leases = {}
        self._outstanding = self._admitted = 0
        self._journal = None

    def _attach_journal(self, journal):
        """Install once, before publishing the coordinator to the host."""
        _require(self._journal is None and not self._admitted, "journal_error")
        journal.restore(self._restore)
        self._journal = journal

    def _restore(self, rows):
        # Called during startup inside the journal's recovery transaction.
        # Reject the whole run on any mismatch, before changing its owner.
        _require(len(rows) <= self._max_jobs, "journal_error")
        for workspace, actor, job_id, slot, status in rows:
            space = self._spaces.get(workspace)
            _require(space and _name(job_id) and job_id not in space.jobs
                     and space.roles.get(actor) in ("reader", "admin") and slot in space.origins
                     and status in ("pending", "done", "failed", "lost", "cancelled"), "journal_error")
            job = _Job(job_id, actor, slot, space.origins[slot], status)
            if status == "pending":
                _require(self._outstanding < self._capacity and space.counts["queued"] < space.quota,
                         "journal_error")
            self._admit(space, job)

    def _admit(self, space, job):
        space.jobs[job.id] = job
        space.counts["submitted"] += 1
        self._admitted += 1
        if job.status == "pending":
            space.pending.setdefault(job.origin, deque()).append(job)
            space.counts["queued"] += 1
            self._outstanding += 1
        else:
            space.counts[job.status] += 1

    def _actor(self, workspace, actor):
        space = self._spaces.get(workspace) if _name(workspace) else None
        _require(space and _name(actor) and actor in space.roles, "forbidden")
        return space, space.roles[actor]

    def _worker(self, worker, revision):
        _require(_name(worker) and worker in self._workers, "forbidden")
        _require(revision == self._revision, "wrong_revision")
        return self._spaces[self._workers[worker]]

    def _status(self, job):
        return dict(id=job.id, revision=self._revision, status=job.status)

    def _finish(self, worker, status, *, reply=None, now=None):
        job = self._leases[worker]
        space = self._spaces[self._workers[worker]]
        if self._journal is not None:
            self._journal.transition(self._workers[worker], job.id, "running", status)
        if reply is not None:
            while (len(space.retained) >= space.quota
                   or space.counts["retained_bytes"] + len(reply) > self._budget):
                space.remove_reply("evicted")
            job.reply, job.expires = reply, now + self._ttl
            space.retained[job.id] = job
            space.counts["retained_bytes"] += len(reply)
        del self._leases[worker]
        self._busy[job.origin] -= 1
        self._outstanding -= 1
        space.counts["active"] -= 1
        space.counts[status] += 1
        job.status, job.lease = status, None
        space.record(status)

    def _expire(self, now):
        lost = [worker for worker, job in self._leases.items() if now >= job.expires]
        for worker in lost:
            self._finish(worker, "lost")
        for space in self._spaces.values():
            while space.retained and next(iter(space.retained.values())).expires <= now:
                space.remove_reply("expired")
        return len(lost)

    def expire(self):
        """Mark expired leases lost, purge expired bodies and return the new lost count."""
        with self._lock:
            return self._expire(self._clock())

    def submit(self, workspace, actor, job_id, revision, slot):
        with self._lock:
            space, role = self._actor(workspace, actor)
            _require(role != "viewer", "forbidden")
            _require(revision == self._revision, "wrong_revision")
            _require(_name(job_id) and _name(slot) and slot in space.origins, "invalid_job")
            self._expire(self._clock())
            if job_id in space.jobs:
                job = space.jobs[job_id]
                _require(job.actor == actor and job.slot == slot, "conflict")
                space.counts["duplicates"] += 1
                return self._status(job)
            _require(self._admitted < self._max_jobs, "revision_full")
            _require(self._outstanding < self._capacity, "full")
            _require(space.counts["active"] + space.counts["queued"] < space.quota, "quota")
            job = _Job(job_id, actor, slot, space.origins[slot])
            if self._journal is not None:
                self._journal.admit(workspace, actor, job_id, slot)
            self._admit(space, job)
            space.record("submitted")
            return self._status(job)

    def pull(self, worker, revision):
        """Rotate unsaturated origins in this workspace, FIFO within each origin."""
        with self._lock:
            space = self._worker(worker, revision)
            now = self._clock()
            self._expire(now)
            # A transport can finish before its worker's outcome is known.
            # Count those leases under the same lock as the new claim.
            if (len(self._leases) >= self._concurrency or worker in self._leases
                    or space.counts["active"] >= space.active):
                return None
            origin = next((key for key in space.pending if self._busy[key] < self._per_origin), None)
            if origin is None:
                return None
            lease = token_hex(16)
            if self._journal is not None:
                # Commit before handing this attempt to any transport.
                next_job = space.pending[origin][0]
                self._journal.transition(self._workers[worker], next_job.id, "pending", "running")
                now = self._clock()
            queue = space.pending.pop(origin)
            job = queue.popleft()
            if queue:
                space.pending[origin] = queue
            job.status, job.lease, job.expires = "running", lease, now + self._lease
            self._leases[worker] = job
            self._busy[origin] += 1
            space.counts["queued"] -= 1
            space.counts["active"] += 1
            space.record("claimed")
            return dict(workspace=self._workers[worker], id=job.id, revision=revision, slot=job.slot,
                        lease=lease, lease_seconds=self._lease)

    def _claim(self, worker, revision, job_id, lease):
        space = self._worker(worker, revision)
        now = self._clock()
        self._expire(now)
        job = self._leases.get(worker)
        _require(job and job.id == job_id and job.lease == lease, "stale_lease")
        return space, job, now

    def complete(self, worker, revision, job_id, lease, reply):
        """Accept a single UTF-8 JSON result. Invalid worker output ends this attempt."""
        with self._lock:
            _, job, now = self._claim(worker, revision, job_id, lease)
            try:
                _validate_reply(reply, self._maximum)
            except SchedulerError:
                self._finish(worker, "failed")
                raise
            self._finish(worker, "done", reply=reply, now=now)
            return self._status(job)

    def fail(self, worker, revision, job_id, lease):
        """Acknowledge a stopped, unsuccessful read. A lost reply instead expires."""
        with self._lock:
            _, job, _ = self._claim(worker, revision, job_id, lease)
            self._finish(worker, "failed")
            return self._status(job)

    def _access(self, workspace, actor, job_id):
        space, role = self._actor(workspace, actor)
        self._expire(self._clock())
        job = space.jobs.get(job_id) if _name(job_id) else None
        _require(job and (role != "reader" or job.actor == actor), "not_found")
        return space, job, role

    def get(self, workspace, actor, job_id):
        with self._lock:
            _, job, role = self._access(workspace, actor, job_id)
            result = self._status(job)
            if role != "viewer" and job.reply is not None:
                result["reply"] = json.loads(job.reply)
            return result

    def cancel(self, workspace, actor, job_id):
        with self._lock:
            space, job, role = self._access(workspace, actor, job_id)
            _require(role != "viewer", "forbidden")
            _require(job.status == "pending", "not_pending")
            if self._journal is not None:
                self._journal.transition(workspace, job_id, "pending", "cancelled")
            queue = space.pending[job.origin]
            queue.remove(job)
            if not queue:
                del space.pending[job.origin]
            job.status = "cancelled"
            space.counts["queued"] -= 1
            space.counts["cancelled"] += 1
            self._outstanding -= 1
            space.record("cancelled")
            return self._status(job)

    def stats(self, workspace, actor):
        """Workspace counts only. Excludes identifiers, leases, destinations and payloads."""
        with self._lock:
            space, _ = self._actor(workspace, actor)
            self._expire(self._clock())
            return dict(space.counts, retained=len(space.retained))

    def audit(self, workspace, actor):
        """Admin-only snapshots, oldest first. Dropped counts overwritten events."""
        with self._lock:
            space, role = self._actor(workspace, actor)
            _require(role == "admin", "forbidden")
            self._expire(self._clock())
            if space.events is None:
                return dict(capacity=0, dropped=0, events=[])
            return dict(capacity=space.events.maxlen, dropped=space.sequence - len(space.events),
                        events=[event.copy() for event in space.events])
