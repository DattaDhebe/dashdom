"""Opt-in, bounded soak of named MCP sessions on a single loopback origin."""

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
from hashlib import file_digest
import json
import math
import os
from pathlib import Path
import platform
import re
import signal
import sys
import tempfile
from time import monotonic, time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
from compat.engine_health import resident_bytes
from compat.sessions import PHASES, STATE
from mcp_client import PROTOCOL


# Only fixed categories may leave the loopback test. MCP messages, exception
# text, headers and even structured diagnostic fields may contain page data.
STAGES = {
    "profile": "storage", "policy": "request", "dns": "request", "http": "request",
    "redirect": "request", "limit": "request", "url": "navigation", "no_page": "navigation",
    "history": "navigation", "timeout": "wait", "javascript": "script",
    "stale_reference": "interaction", "selector": "document", "document": "document",
}
SCRIPT_REASONS = {
    "script error: script execution timed out": "turn_timeout",
    "script error: classic script 1: script execution timed out": "classic_timeout",
    "script error: browser API installation timed out": "install_timeout",
    "script error: could not install browser APIs": "install_failed",
    "script error: could not start page worker": "worker_start",
    "script error: page initialization failed": "worker_init",
}


def failure(reply):
    if "error" in reply:
        error = reply["error"]
        code = error.get("code") if isinstance(error, dict) else None
        if type(code) is int and -32768 <= code <= -32000:
            return dict(reason="rpc", rpc_code=code)
        return dict(reason="rpc")
    details = dict(reason="tool")
    content = reply["result"].get("structuredContent")
    diagnostic = content.get("diagnostic") if isinstance(content, dict) else None
    if isinstance(diagnostic, dict):
        code = diagnostic.get("code")
        if isinstance(code, str) and code in STAGES and diagnostic.get("stage") == STAGES[code]:
            details.update(code=code, stage=STAGES[code])
            error = content.get("error")
            if code == "javascript" and isinstance(error, str) and error in SCRIPT_REASONS:
                details["detail"] = SCRIPT_REASONS[error]
    return details


def groups(count):
    workers = math.ceil(count / 32)
    return [list(range(offset, count, workers)) for offset in range(workers)]


def owner(round_id, slot):
    return f"r{round_id}-s{slot}"


def page(phase, who):
    if phase != "open":
        return f"<output></output><script>document.querySelector('output').textContent={STATE}</script>"
    return f"""<button aria-label="Read"></button><output></output><script>
        const owner = "{who}";
        const prior = [localStorage.getItem('owner'), sessionStorage.getItem('owner')].join('|');
        localStorage.setItem('owner', owner);
        sessionStorage.setItem('owner', owner);
        history.replaceState({{owner}}, '', location.href);
        document.querySelector('button').onclick = () => {{
            document.querySelector('output').textContent =
                {STATE} + '|' + history.state.owner + '|' + owner + '|' + prior;
        }};
    </script>"""


class Site:
    def __init__(self, page_builder=None):
        self.page_builder = page_builder
        self.handlers = set()
        self.requests = self.peak = 0
        self.invalid = Counter()
        self.begin(0, 0)

    def begin(self, round_id, count):
        self.people = {owner(round_id, slot) for slot in range(count)}
        self.seen = set()
        self.pending = self.round_peak = 0
        self.gate = asyncio.Event()

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.handlers.add(task)
        step = "read"
        try:
            async with asyncio.timeout(30):
                raw = await reader.readuntil(b"\r\n\r\n")
                self.requests += 1
                step = "request"
                line, *headers = raw.decode("ascii").split("\r\n")
                match = re.fullmatch(r"GET /(open|revisit|reopen)/([a-z0-9-]+) HTTP/1\.[01]", line)
                if not match:
                    raise ValueError
                phase, who = match.groups()
                cookies = [h.split(":", 1)[1].strip() for h in headers if h.lower().startswith("cookie:")]
                expected = [f"owner={who}"] if phase == "revisit" else []
                if who not in self.people or (phase, who) in self.seen:
                    raise ValueError
                step = "cookie"
                if cookies != expected:
                    raise ValueError
                self.seen.add((phase, who))
                step = "barrier"
                if phase == "open":
                    # No initial response may finish before every distinct session arrives.
                    self.pending += 1
                    self.round_peak = max(self.round_peak, self.pending)
                    self.peak = max(self.peak, self.pending)
                    if self.pending == len(self.people):
                        self.gate.set()
                    try:
                        await self.gate.wait()
                    finally:
                        self.pending -= 1
                step = "response"
                render = self.page_builder or page
                body = ("<!doctype html><body>" + render(phase, who)).encode()
                cookie = f"Set-Cookie: owner={who}; Path=/\r\n" if phase == "open" else ""
                writer.write(("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                              f"Content-Length: {len(body)}\r\n{cookie}Connection: close\r\n\r\n").encode() + body)
                await writer.drain()
        except (ValueError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            self.invalid[step] += 1
            self.gate.set()
        finally:
            writer.close()
            self.handlers.discard(task)


def operation(phase, origin, who):
    if phase == "interact":
        return "dashdom_click", {"target": {"role": "button", "name": "Read"}}
    if phase in ("close", "release"):
        return "dashdom_close_session", {}
    return "dashdom_navigate", {"url": f"{origin}/{phase}/{who}"}


def valid(value, phase, origin, who, session):
    if not isinstance(value, dict):
        return False
    if phase in ("close", "release"):
        return value.get("closed") is True and value.get("session_id") == session
    state = f"owner={who}|{who}|{who}"
    route = "open" if phase == "interact" else phase
    text = {"open": "", "interact": f"{state}|{who}|{who}||", "revisit": state, "reopen": "||"}[phase]
    return (value.get("url") == f"{origin}/{route}/{who}"
            and value.get("status") == 200 and value.get("text") == text)


class Worker:
    def __init__(self, proc, slots):
        self.proc, self.slots, self.serial = proc, slots, 0

    def send(self, method, params, notify=False):
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            self.serial += 1
            msg["id"] = self.serial
        self.proc.stdin.write(json.dumps(msg).encode() + b"\n")
        return self.serial

    async def receive(self):
        while True:
            raw = await self.proc.stdout.readline()
            if not raw:
                raise EOFError
            msg = json.loads(raw)
            if msg.get("jsonrpc") != "2.0":
                raise ValueError
            if "id" not in msg and msg.get("method", "").startswith("notifications/"):
                continue
            if type(msg.get("id")) is not int:
                raise ValueError
            return msg

    async def handshake(self):
        self.send("initialize", dict(protocolVersion=PROTOCOL, capabilities={},
                                     clientInfo={"name": "dashdom-soak", "version": "1"}))
        reply = await self.receive()
        if reply["id"] != self.serial or reply["result"]["protocolVersion"] != PROTOCOL:
            raise ValueError
        version = reply["result"]["serverInfo"]["version"]
        if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][\w.+-]{1,48})?", version):
            raise ValueError
        self.send("notifications/initialized", {}, notify=True)
        self.send("tools/list", {})
        reply = await self.receive()
        tools = {tool["name"] for tool in reply["result"]["tools"]}
        if reply["id"] != self.serial or not {"dashdom_click", "dashdom_close_session", "dashdom_navigate"} <= tools:
            raise ValueError
        return version

    async def batch(self, phase, site, report):
        pending = {}
        started = monotonic()
        for slot in self.slots:
            who = owner(report["rounds_started"], slot)
            session = f"tab-{slot}"
            tool, args = operation(phase, site.origin, who)
            key = self.send("tools/call", {"name": tool, "arguments": dict(args, session_id=session)})
            pending[key] = slot, who, session
        await self.proc.stdin.drain()
        while pending:
            reply = await self.receive()
            slot, who, session = pending.pop(reply["id"])
            row = report["last_samples"][slot]
            result = reply.get("result", {})
            if "error" in reply or result.get("isError"):
                row.update(status="failed", **failure(reply))
            elif not valid(result.get("structuredContent"), phase, site.origin, who, session):
                row.update(status="failed", reason="state")
            else:
                report["checks"][phase] += 1
                row["status"] = "checked"
                if phase == "open":
                    report["_opened"] += 1
                    report["peak_open_sessions"] = max(report["peak_open_sessions"], report["_opened"])
                if phase == "release":
                    row.update(status="passed", elapsed_ms=millis(report["_round_start"]))
            if row["status"] == "failed":
                row["batch_elapsed_ms"] = millis(started)
                site.gate.set()

    async def close(self):
        self.proc.stdin.close()
        try:
            async with asyncio.timeout(4):
                clean = True
                while await self.proc.stdout.read(4096):
                    clean = False
                return await self.proc.wait() == 0 and clean
        except (OSError, TimeoutError):
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
            await asyncio.wait_for(self.proc.wait(), 2)
            return False


def millis(start):
    return math.ceil((monotonic() - start) * 1000)


def percentiles(hist):
    # Integer milliseconds bound memory by round timeout, independent of run length.
    total = sum(hist.values())
    result = {"count": total}
    seen = 0
    for ms, n in sorted(hist.items()):
        seen += n
        for p in (50, 95, 99):
            if 100 * seen >= p * total:
                result.setdefault(f"p{p}", ms)
    return result


def memory(workers, report, stage, limit):
    info = report["sampled_worker_rss_bytes"]
    try:
        values = [resident_bytes(w.proc.pid) for w in workers] if sys.platform in ("linux", "win32") else []
    except (OSError, IndexError):
        values = []
    if not values or any(type(value) is not int or value <= 0 for value in values):
        info["unavailable"] += 1
        if limit:
            raise MemoryError
        return
    size = sum(values)
    info[stage] = size
    info["peak"] = max(info.get("peak", 0), size)
    info["samples"] += 1
    if limit and size > limit * 1024**2:
        raise MemoryError
    if stage == "last_release":
        hours = max(24, math.ceil((report.get("requested_seconds") or 0) / 3600))
        record_release(info, report["_round_start"] - report["_start"], size, hours=hours)


def record_release(info, start_seconds, size, *, hours=24):
    # A final round that starts at the deadline belongs to the last bucket.
    hour = min(hours, 1 + int(start_seconds // 3600))
    series = info.setdefault("release_hours", [])
    if not series or series[-1]["hour"] != hour:
        series.append(dict(hour=hour, count=0, minimum=size, maximum=size, total=0))
    bucket = series[-1]
    bucket["count"] += 1
    bucket["minimum"] = min(bucket["minimum"], size)
    bucket["maximum"] = max(bucket["maximum"], size)
    bucket["total"] += size


def snapshot(report, hist, start):
    view = {key: value for key, value in report.items() if not key.startswith("_")}
    if "required_version" in report:
        view["checkpoint_utc"] = datetime.now(timezone.utc).isoformat()
    elapsed = report.get("_end", monotonic()) - start if start is not None else 0
    failures = sum(row["status"] == "failed" for row in report["last_samples"])
    total = report["rounds_started"] * report["sessions"]
    passed = sum(hist.values())
    view.update(elapsed_seconds=round(elapsed, 6), samples_started=total,
                samples_passed=passed, samples_failed=failures,
                samples_incomplete=total - passed - failures,
                session_completion_ms=percentiles(hist))
    return view


def save(path, data):
    if not path:
        return
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


async def exercise(workers, site, report, hist, limit):
    count = report["sessions"]
    report["rounds_started"] += 1
    site.begin(report["rounds_started"], count)
    rows = report["last_samples"] = [dict(slot=i, status="pending") for i in range(count)]
    report["_round_start"] = monotonic()
    report["_opened"] = 0
    for phase in PHASES:
        for row in rows:
            row.update(phase=phase, status="pending")
        report["phase"] = phase
        report["_phase_start"] = monotonic()
        results = await asyncio.gather(*(w.batch(phase, site, report) for w in workers),
                                       return_exceptions=True)
        for worker, outcome in zip(workers, results):
            if isinstance(outcome, BaseException):
                for slot in worker.slots:
                    if rows[slot]["status"] == "pending":
                        rows[slot].update(status="failed", reason="protocol")
        if any(isinstance(outcome, BaseException) for outcome in results):
            raise ValueError
        expected = "passed" if phase == "release" else "checked"
        if (len(rows) != count or site.invalid
                or any(row["slot"] != slot or row["status"] != expected for slot, row in enumerate(rows))
                or report["checks"][phase] != count * report["rounds_started"]):
            raise ValueError
        if phase == "open":
            memory(workers, report, "last_open", limit)
    if (site.round_peak != count or len(site.seen) != 3 * count
            or site.requests != 3 * count * report["rounds_started"]):
        raise ValueError
    memory(workers, report, "last_release", limit)
    if millis(report["_round_start"]) > report["round_timeout_seconds"] * 1000:
        raise TimeoutError
    hist.update(row["elapsed_ms"] for row in rows)
    report["rounds_passed"] += 1


def wall_gap(report, previous, now):
    # On some hosts the monotonic clock stops during machine sleep.
    gap = math.ceil((now - previous) * 1000)
    report["max_wall_start_gap_ms"] = max(report["max_wall_start_gap_ms"], gap)
    if now < previous or gap > report["interval_ms"] + report["round_timeout_seconds"] * 1000:
        report["phase"] = "wall_clock"
        raise TimeoutError


async def run(args, *, required_identity=None):
    binary = args.dashdom.resolve(strict=True)
    layout = groups(args.sessions)
    with binary.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    report = dict(schema="dashdom-soak-v1", status="running", phase="startup",
                  started_utc=datetime.now(timezone.utc).isoformat(),
                  executable_sha256=digest, system=platform.system(), architecture=platform.machine(),
                  origin="loopback", sessions=args.sessions, sessions_per_worker=list(map(len, layout)),
                  requested_seconds=args.duration_seconds, requested_rounds=args.rounds,
                  interval_ms=args.interval_ms, round_timeout_seconds=args.timeout_seconds,
                  rss_limit_mib=args.max_rss_mib, sampled_worker_rss_bytes={"samples": 0, "unavailable": 0},
                  peak_open_sessions=0, rounds_started=0, rounds_passed=0, last_samples=[],
                  checks=dict.fromkeys(PHASES, 0))
    if required_identity is not None:
        version, expected_digest = required_identity
        if digest != expected_digest:
            raise ValueError("Executable digest mismatch")
        report.update(required_version=version, max_wall_start_gap_ms=0)
    if args.checkpoint:
        args.checkpoint.touch(exist_ok=False)
    workers, site, hist, start = [], Site(), Counter(), None
    server = None
    try:
        save(args.checkpoint, snapshot(report, hist, start))
        server = await asyncio.start_server(site.handle, "127.0.0.1", 0, backlog=200, limit=8192)
        site.origin = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        cold = monotonic()
        async with asyncio.timeout(args.timeout_seconds):
            for slots in layout:
                proc = await asyncio.create_subprocess_exec(
                    str(binary), "--allow-private-network", "--allow-origin", site.origin, "mcp",
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, limit=1024 * 1024,
                    env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
                workers.append(Worker(proc, slots))
            versions = await asyncio.gather(*(w.handshake() for w in workers), return_exceptions=True)
            if any(not isinstance(v, str) for v in versions) or len(set(versions)) != 1:
                raise ValueError
        if required_identity is not None and versions[0] != report["required_version"]:
            report["phase"] = "identity"
            raise ValueError("Unexpected MCP version")
        report.update(version=versions[0], worker_startup_ms=millis(cold))
        memory(workers, report, "initial", args.max_rss_mib)
        report["_start"] = start = monotonic()
        next_save = start
        previous = start
        previous_wall = time()
        report.update(max_start_gap_ms=0, active_ms=0)
        while True:
            if required_identity is not None:
                current_wall = time()
                wall_gap(report, previous_wall, current_wall)
                previous_wall = current_wall
            gap = millis(previous)
            report["max_start_gap_ms"] = max(report["max_start_gap_ms"], gap)
            if gap > args.interval_ms + args.timeout_seconds * 1000:
                raise TimeoutError
            previous = monotonic()
            async with asyncio.timeout(args.timeout_seconds):
                await exercise(workers, site, report, hist, args.max_rss_mib)
            report["active_ms"] += round((monotonic() - previous) * 1000)
            report.update(phase="completed_round", requests=site.requests,
                          peak_pending_initial_requests=site.peak)
            now = monotonic()
            if args.rounds and report["rounds_passed"] >= args.rounds:
                break
            if args.duration_seconds and now - start >= args.duration_seconds:
                break
            if args.checkpoint and (required_identity is not None or now >= next_save):
                save(args.checkpoint, snapshot(report, hist, start))
                next_save = now + 60
            if args.duration_seconds:
                wake = min(report["_round_start"] + args.interval_ms / 1000, start + args.duration_seconds)
                await asyncio.sleep(max(0, wake - monotonic()))
                # A timer may fire one clock tick early. Do not accumulate
                # those ticks into an extra start in a weekly hour bucket.
                while required_identity is not None and (remaining := wake - monotonic()) > 0:
                    await asyncio.sleep(remaining)
        report.update(status="passed", phase="complete")
    except (Exception, asyncio.CancelledError) as exc:
        interrupted = isinstance(exc, asyncio.CancelledError)
        report.update(status="interrupted" if interrupted else "failed", reason=type(exc).__name__)
        if report["rounds_started"] > report["rounds_passed"]:
            if "_phase_start" in report:
                report["failed_phase_ms"] = millis(report["_phase_start"])
            for row in report["last_samples"]:
                if isinstance(exc, TimeoutError) and row["status"] == "pending":
                    row.update(status="failed", reason="timeout")
                elif row["status"] != "failed":
                    row["status"] = "incomplete"
                if row["status"] == "failed":
                    row["worker"] = row["slot"] % len(layout)
    finally:
        report["_end"] = monotonic()
        site.gate.set()
        if server:
            server.close()
            await server.wait_closed()
        for task in site.handlers:
            task.cancel()
        await asyncio.gather(*site.handlers, return_exceptions=True)
        outcomes = await asyncio.gather(*(w.close() for w in workers), return_exceptions=True)
        clean = len(workers) == len(layout) and all(outcome is True for outcome in outcomes)
        report.update(clean_exit=clean, requests=site.requests, peak_pending_initial_requests=site.peak)
        if site.invalid:
            report["fixture_errors"] = dict(site.invalid)
        if report["status"] == "passed" and (not clean or site.invalid):
            report.update(status="failed", phase="shutdown", reason="unclean")
    final = snapshot(report, hist, start)
    save(args.checkpoint, final)
    return final


def options(argv=None):
    def bounded(low, high):
        def parse(text):
            n = int(text)
            if not low <= n <= high:
                raise argparse.ArgumentTypeError(f"expected {low} to {high}")
            return n
        return parse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--sessions", type=bounded(1, 100), default=2)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rounds", type=bounded(1, 1000))
    mode.add_argument("--duration-seconds", type=bounded(1, 86400))
    parser.add_argument("--interval-ms", type=bounded(100, 60000), default=5000,
                        help="minimum start spacing during duration runs, except the final round")
    parser.add_argument("--timeout-seconds", type=bounded(1, 30), default=30)
    parser.add_argument("--max-rss-mib", type=bounded(1, 65536))
    parser.add_argument("--checkpoint", type=Path, help="new path for an atomic progress summary")
    args = parser.parse_args(argv)
    if not args.duration_seconds and not args.rounds:
        args.rounds = 1
    return args


async def main(args, *, required_identity=None):
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    signal.signal(signal.SIGTERM, lambda *_: loop.call_soon_threadsafe(task.cancel))
    return await run(args, required_identity=required_identity)


if __name__ == "__main__":
    try:
        result = asyncio.run(main(options()))
    except (OSError, KeyboardInterrupt) as error:
        result = dict(status="failed", reason=type(error).__name__)
    print(json.dumps(result, indent=2))
    sys.exit(int(result["status"] != "passed"))
