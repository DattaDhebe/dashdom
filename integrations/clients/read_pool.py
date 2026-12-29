"""Bounded local MCP pool for independent page reads. No task is retried."""

import argparse
from collections import Counter
from concurrent.futures import Future
import ipaddress
import json
from pathlib import Path
import re
import sys
from threading import Condition, Thread, current_thread
from time import monotonic
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "integrations" / "isolation"))
from origins import origin_arguments
from serve import Browser
from worker_budget import add_budget_arguments, resolve_budget

POLICIES = {"windows-job": "win32", "linux-sandbox": "linux", "macos-limits": "darwin"}


class ReadError(RuntimeError):
    """A read or its session cleanup failed. The worker is discarded."""


def _bounded(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Expected an integer between {low} and {high}")
    return value


def _origin(url):
    # This key only schedules work. Native DashDOM rechecks the URL, every
    # redirect and the resolved addresses against the pinned worker policy.
    if type(url) is not str or len(url.encode()) > 16384 or re.search(r"[\x00-\x20\\\x7f]", url):
        raise ValueError("Invalid read URL")
    parsed = urlsplit(url)
    origin_arguments([f"{parsed.scheme}://{parsed.netloc}"])
    host = parsed.hostname
    try:
        address = ipaddress.ip_address(host)
        host = f"[{address}]" if address.version == 6 else str(address)
    except ValueError:
        # Require ASCII DNS labels or canonical IPs. Alternative IPv4 spellings
        # must not create extra scheduling slots for a single native origin.
        if (not re.fullmatch(r"[a-z0-9.-]+", host) or host.endswith(".")
                or re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", host.split(".")[-1])):
            raise ValueError("Expected an ASCII hostname or IP address")
    default = 443 if parsed.scheme == "https" else 80
    port = f":{parsed.port}" if parsed.port and parsed.port != default else ""
    return f"{parsed.scheme}://{host}{port}"


def _read(worker, url, selector, limit, *, javascript):
    def call(name, **args):
        response = worker.call(name, dict(args, session_id="read"))
        if response.get("isError") or not isinstance(response.get("structuredContent"), dict):
            raise ReadError
        return response["structuredContent"]

    try:
        # The compact text view omits HTTP status. Project the full reply here.
        page = call("dashdom_navigate", url=url, view="full", javascript=javascript)
        result = {key: page[key] for key in ("url", "status", "title", "text")}
        if selector is not None:
            result["texts"] = call("dashdom_extract", selector=selector, text_only=True, limit=limit)["texts"]
        return result
    finally:
        ack = call("dashdom_close_session")
        if ack.get("closed") is not True or ack.get("session_id") != "read":
            raise ReadError


def _pressure(worker, ceiling_mib):
    if ceiling_mib is None:
        return False
    if sys.platform == "win32":
        peak = worker._job.limits().PeakProcessMemoryUsed
    else:
        status = Path(f"/proc/{worker._proc.pid}/status").read_text()
        peak = int(re.search(r"^VmHWM:\s+(\d+) kB$", status, re.MULTILINE)[1]) * 1024
    if not peak:
        raise ReadError
    return peak >= ceiling_mib * 1024**2


class ReadPool:
    """A context-managed queue. Submit returns a concurrent.futures.Future."""

    def __init__(self, binary="dashdom", *, workers=2, per_origin=1, capacity=16,
                 idle_seconds=30, max_reads=100, allowed_origins=None, policy=None,
                 cpu_seconds=None, memory_mib=None, retire_mib=None, javascript=False):
        if type(javascript) is not bool:
            raise ValueError("Expected a boolean JavaScript setting")
        self._javascript = javascript
        workers = _bounded(workers, 1, 16)
        self._per_origin = _bounded(per_origin, 1, workers)
        self._capacity = _bounded(capacity, workers, 256)
        self._idle = _bounded(idle_seconds, 1, 3600)
        self._max_reads = _bounded(max_reads, 1, 10000)
        origin_arguments(allowed_origins)
        self._allowed = None if allowed_origins is None else frozenset(map(_origin, allowed_origins))
        if policy is not None and POLICIES.get(policy) != sys.platform:
            raise ValueError("Unsupported native resource policy")
        self._settings = dict(windows_job=policy == "windows-job", linux_sandbox=policy == "linux-sandbox",
                              macos_limits=policy == "macos-limits", cpu_seconds=cpu_seconds, memory_mib=memory_mib)
        budget = resolve_budget(**self._settings)
        if retire_mib is not None:
            if budget is None or budget.memory_mib is None:
                raise ValueError("Memory retirement requires a Windows Job or Linux sandbox")
            _bounded(retire_mib, 1, budget.memory_mib)
        self._retire_mib = retire_mib
        self._binary = binary
        self._ready = Condition()
        self._queue = []
        self._busy = Counter()
        self._stats = Counter()
        self._closing = False
        self._threads = []
        try:
            for _ in range(workers):
                thread = Thread(target=self._run, name="DashDOM read pool")
                thread.start()
                self._threads.append(thread)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        self.close(cancel_pending=kind is not None)

    def submit(self, url, *, selector=None, limit=20):
        origin = _origin(url)
        if self._allowed is not None and origin not in self._allowed:
            raise ValueError("Origin is outside the operator list")
        if selector is not None and (type(selector) is not str or not selector.strip()
                                     or len(selector.encode()) > 4096):
            raise ValueError("Expected a nonempty CSS selector up to 4096 bytes")
        _bounded(limit, 1, 100)
        future = Future()
        with self._ready:
            if self._closing:
                raise RuntimeError("Pool closed")
            for job in self._queue[:]:
                if job[1].cancelled():
                    self._queue.remove(job)
                    job[1].set_running_or_notify_cancel()
            if len(self._queue) + sum(self._busy.values()) >= self._capacity:
                raise BufferError("Read pool is full")
            self._queue.append((origin, future, (url, selector, limit)))
            self._ready.notify_all()
        return future

    def stats(self):
        with self._ready:
            return dict(self._stats, active=sum(self._busy.values()),
                        queued=sum(not item[1].cancelled() for item in self._queue))

    def close(self, *, cancel_pending=False):
        with self._ready:
            self._closing = True
            pending = []
            if cancel_pending:
                pending, self._queue = self._queue, []
            self._ready.notify_all()
        for _, future, _ in pending:
            future.cancel()
            future.set_running_or_notify_cancel()
        if current_thread() not in self._threads:
            for thread in self._threads:
                thread.join()
            if self._stats["cleanup_errors"]:
                raise ReadError("Worker cleanup failed")

    def _take(self, expires):
        with self._ready:
            while True:
                if self._closing and not self._queue:
                    return None
                wait = None if expires is None else expires - monotonic()
                if wait is not None and wait <= 0:
                    return "idle"
                # Skip saturated origins without occupying a worker on a semaphore.
                for i, (origin, future, args) in enumerate(self._queue):
                    if self._busy[origin] < self._per_origin:
                        self._queue.pop(i)
                        if not future.set_running_or_notify_cancel():
                            break
                        self._busy[origin] += 1
                        return origin, future, args
                else:
                    self._ready.wait(wait)

    def _run(self):
        worker = pinned = expires = None
        reads = 0

        def retire(reason):
            nonlocal worker, pinned, expires
            if worker is None:
                return True
            previous, worker, pinned, expires = worker, None, None, None
            try:
                previous.close()
            except Exception:
                with self._ready:
                    self._stats["cleanup_errors"] += 1
                self.close(cancel_pending=True)
                return False
            with self._ready:
                self._stats["retired_" + reason] += 1
            return True

        try:
            while True:
                item = self._take(expires)
                if item is None:
                    return
                if item == "idle":
                    retire("idle")
                    continue
                origin, future, args = item
                failed = False
                try:
                    if pinned != origin:
                        if not retire("origin"):
                            raise ReadError
                        worker = Browser(self._binary, allowed_origins=[origin], **self._settings)
                        pinned, reads = origin, 0
                        with self._ready:
                            self._stats["started"] += 1
                    result = _read(worker, *args, javascript=self._javascript)
                    reads += 1
                    expires = monotonic() + self._idle
                    if _pressure(worker, self._retire_mib):
                        failed = not retire("memory")
                    elif reads >= self._max_reads:
                        failed = not retire("limit")
                except Exception:
                    failed = True
                    retire("error")
                finally:
                    with self._ready:
                        self._busy[origin] -= 1
                        if not self._busy[origin]:
                            del self._busy[origin]
                        self._stats["failed" if failed else "completed"] += 1
                        self._ready.notify_all()
                if failed:
                    future.set_exception(ReadError("Page read or worker reset failed"))
                else:
                    future.set_result(result)
                item = future = args = result = None
        finally:
            retire("shutdown")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", default="dashdom", dest="binary")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--per-origin", type=int, default=1)
    parser.add_argument("--capacity", type=int, default=16)
    parser.add_argument("--idle-seconds", type=int, default=30)
    parser.add_argument("--max-reads", type=int, default=100)
    parser.add_argument("--allow-origin", dest="allowed_origins", action="append")
    parser.add_argument("--javascript", action="store_true",
                        help="Run page scripts for every read in this pool (default: off)")
    parser.add_argument("--policy", choices=POLICIES)
    add_budget_arguments(parser)
    parser.add_argument("--retire-mib", type=int)
    parser.add_argument("--selector")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("urls", nargs="+", metavar="URL")
    options = vars(parser.parse_args())
    urls, selector, limit = (options.pop(name) for name in ("urls", "selector", "limit"))
    if len(urls) > options["capacity"]:
        parser.error("Number of URLs exceeds capacity")
    failed = False
    with ReadPool(**options) as pool:
        jobs = [pool.submit(url, selector=selector, limit=limit) for url in urls]
        for i, job in enumerate(jobs):
            try:
                row = dict(index=i, page=job.result())
            except ReadError:
                row = dict(index=i, error="read_failed")
                failed = True
            print(json.dumps(row), flush=True)
    print(json.dumps(pool.stats()), file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, RuntimeError, OSError):
        sys.exit("Invalid read pool configuration, URL or worker state")
