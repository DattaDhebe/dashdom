"""Plan or run a static or scripted MCP overlap trial on a synthetic loopback site."""

import argparse
import asyncio
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import platform
import re
import signal
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_endurance import number, require, unique
import soak

STATIC_PHASES = ("open", "snapshot", "revisit", "close", "reopen", "release")


def phases(javascript):
    return soak.PHASES if javascript else STATIC_PHASES


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    identity = parser.add_mutually_exclusive_group(required=True)
    identity.add_argument("--dashdom", type=Path)
    identity.add_argument("--sha256", help="trusted executable digest for offline --check only")
    parser.add_argument("--sessions", type=int, default=4)
    parser.add_argument("--javascript", action="store_true",
                        help="use a live script and check each tab's own state with a button click")
    parser.add_argument("--tabs-per-worker", type=int, default=25)
    parser.add_argument("--max-rss-mib", type=int, default=512)
    parser.add_argument("--timeout-seconds", type=int, default=30)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="launch the planned trial")
    mode.add_argument("--check", type=Path, help="verify a saved summary without launching workers")
    args = parser.parse_args(argv)
    if args.sha256 is not None and (not args.check or not re.fullmatch("[0-9a-f]{64}", args.sha256)):
        parser.error("--sha256 requires --check and a lowercase SHA-256 digest")
    if not (1 <= args.sessions <= 500 and 1 <= args.tabs_per_worker <= 25
            and args.sessions <= 20 * args.tabs_per_worker):
        parser.error("choose 1-500 sessions on up to 20 workers with 1-25 tabs each")
    if not (1 <= args.max_rss_mib <= 1024 and 1 <= args.timeout_seconds <= 30):
        parser.error("choose 1-1024 MiB and a deadline of 1-30 seconds")
    return args


def digest(binary):
    with binary.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def plan(args):
    n, size = args.sessions, args.tabs_per_worker
    layout = [min(size, n - offset) for offset in range(0, n, size)]
    schema = "dashdom-scripted-scale-v1" if args.javascript else "dashdom-static-scale-v1"
    return dict(schema=schema, executable_sha256=args.sha256 or digest(args.dashdom),
                origin="loopback", javascript=args.javascript, sessions=n, processes=len(layout),
                sessions_per_worker=layout, expected_gets=n * 3, expected_tool_calls=n * len(phases(args.javascript)),
                rss_limit_mib=args.max_rss_mib, timeout_seconds=args.timeout_seconds)


def verify(report, expected):
    for key, value in expected.items():
        require(type(report[key]) is type(value) and report[key] == value, "Plan mismatch")
    for size in report["sessions_per_worker"]:
        number(size, 1, 25)
    require(report["status"] == "passed" and report["phase"] == "complete"
            and report["clean_exit"] is True and "reason" not in report, "Incomplete run")
    for key in ("workers_started", "workers_reaped"):
        number(report[key], expected["processes"], expected["processes"])
    require(re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][\w.+-]{1,48})?", report["version"]), "Invalid version")
    n = expected["sessions"]
    for key in ("peak_pending_initial_requests", "verified_live_sessions"):
        number(report[key], n, n)
    for key in ("requests", "verified_requests"):
        number(report[key], 3 * n, 3 * n)
    number(report["fixture_errors"], 0, 0)
    number(report["trial_ms"], 0, expected["timeout_seconds"] * 1000)
    steps = phases(expected["javascript"])
    require(set(report["checks"]) == set(steps), "Incorrect phases")
    for phase in steps:
        number(report["checks"][phase], n, n)
    memory = report["sampled_worker_rss_bytes"]
    require(set(memory) == {"startup", "peak", "samples", "unavailable", *steps}, "Incorrect memory phases")
    number(memory["unavailable"], 0, 0)
    number(memory["samples"], 1 + len(steps), 1 + len(steps))
    peak = number(memory["peak"], 1, expected["rss_limit_mib"] * 2**20)
    require(max(number(memory[key], 1, peak) for key in ("startup", *steps)) == peak,
            "Inconsistent memory samples")


async def batch(worker, site, phase, checks, javascript):
    pending = {}
    for slot in worker.slots:
        who, session = soak.owner(1, slot), f"tab-{slot}"
        if phase == "snapshot":
            tool, arguments = "dashdom_snapshot", {}
        else:
            tool, arguments = soak.operation(phase, site.origin, who)
            if tool == "dashdom_navigate":
                arguments["javascript"] = javascript
        key = worker.send("tools/call", dict(name=tool, arguments=dict(arguments, session_id=session)))
        pending[key] = who, session
    await worker.proc.stdin.drain()
    while pending:
        reply = await worker.receive()
        who, session = pending.pop(reply["id"])
        result = reply.get("result", {})
        require("error" not in reply and not result.get("isError"), "MCP failure")
        value = result["structuredContent"]
        if javascript or phase in ("close", "release"):
            require(soak.valid(value, phase, site.origin, who, session), "Incorrect session state")
        else:
            route = "open" if phase == "snapshot" else phase
            require(value["url"] == f"{site.origin}/{route}/{who}" and value["status"] == 200
                    and value["text"] == "", "Incorrect document")
        checks[phase] += 1


async def run(args, expected):
    workers, site, server = [], soak.Site(), None
    site.begin(1, args.sessions)
    steps = phases(args.javascript)
    report = dict(expected, status="failed", phase="startup", checks=dict.fromkeys(steps, 0),
                  started_utc=datetime.now(timezone.utc).isoformat(), system=platform.system(),
                  architecture=platform.machine(), verified_live_sessions=0,
                  sampled_worker_rss_bytes=dict(samples=0, unavailable=0))
    start = monotonic()
    try:
        async with asyncio.timeout(args.timeout_seconds):
            require(sys.platform in ("linux", "win32"), "RSS monitoring unavailable")
            server = await asyncio.start_server(site.handle, "127.0.0.1", 0, backlog=512, limit=8192)
            site.origin = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
            offset = 0
            for count in expected["sessions_per_worker"]:
                proc = await asyncio.create_subprocess_exec(
                    str(args.dashdom.resolve(strict=True)), "--allow-private-network",
                    "--allow-origin", site.origin, "mcp",
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, limit=1024 * 1024,
                    env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1",
                             TOKIO_WORKER_THREADS="2"))
                workers.append(soak.Worker(proc, range(offset, offset + count)))
                offset += count
            async with asyncio.TaskGroup() as group:
                starts = [group.create_task(w.handshake()) for w in workers]
            versions = {task.result() for task in starts}
            require(len(versions) == 1, "Mixed versions")
            report["version"] = versions.pop()
            soak.memory(workers, report, "startup", args.max_rss_mib)
            for phase in steps:
                report["phase"] = phase
                # Every page must remain open until all original documents
                # have been checked by snapshot or by running their handlers.
                async with asyncio.TaskGroup() as group:
                    for worker in workers:
                        group.create_task(batch(worker, site, phase, report["checks"], args.javascript))
                soak.memory(workers, report, phase, args.max_rss_mib)
                require(not site.invalid, "Unexpected request")
                if phase == "open":
                    require(site.peak == args.sessions, "Missing overlap")
                if phase in ("snapshot", "interact"):
                    report["verified_live_sessions"] = report["checks"][phase]
            report["phase"] = "shutdown"
    except (Exception, asyncio.CancelledError) as exc:
        while isinstance(exc, ExceptionGroup):
            exc = exc.exceptions[0]
        report["reason"] = type(exc).__name__
    finally:
        report["trial_ms"] = soak.millis(start)
        site.gate.set()
        if server:
            server.close()
            for task in site.handlers:
                task.cancel()
            await asyncio.gather(*site.handlers, return_exceptions=True)
            await server.wait_closed()
        results = await asyncio.gather(*(w.close() for w in workers), return_exceptions=True)
        reaped = sum(w.proc.returncode is not None for w in workers)
        clean = reaped == expected["processes"] and all(r is True for r in results)
        report.update(workers_started=len(workers), workers_reaped=reaped)
        report.update(clean_exit=clean, requests=site.requests, verified_requests=len(site.seen),
                      peak_pending_initial_requests=site.peak, fixture_errors=sum(site.invalid.values()))
    if "reason" not in report:
        try:
            require(digest(args.dashdom) == expected["executable_sha256"], "Executable changed")
            verify(dict(report, status="passed", phase="complete"), expected)
            report.update(status="passed", phase="complete")
        except (ValueError, OSError) as exc:
            report["reason"] = type(exc).__name__
    return report


async def trial(args, expected):
    loop, task = asyncio.get_running_loop(), asyncio.current_task()
    signal.signal(signal.SIGTERM, lambda *_: loop.call_soon_threadsafe(task.cancel))
    return await run(args, expected)


def main(args):
    expected = plan(args)
    if args.check:
        with args.check.open("rb") as stream:
            data = stream.read(65537)
        require(len(data) <= 65536, "Oversize report")
        verify(json.loads(data, object_pairs_hook=unique), expected)
        return dict(expected, status="verified")
    if args.run:
        return asyncio.run(trial(args, expected))
    return dict(expected, status="planned")


if __name__ == "__main__":
    try:
        result = main(options())
    except (KeyError, ValueError, TypeError, RecursionError, OSError, KeyboardInterrupt) as error:
        result = dict(status="failed", reason=type(error).__name__)
    print(json.dumps(result, indent=2))
    sys.exit(int(result["status"] == "failed"))
