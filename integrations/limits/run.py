"""Run a single DashDOM read or crawl under Linux process limits."""

import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit


COMMON = {"--json-errors", "--overview", "--wait-for", "--idle-ms"}
OPTIONS = {
    "navigate": COMMON | {"--language", "--no-js", "--timeout-ms", "--extract", "--markdown",
                          "--text", "--find", "--article", "--table", "--offset", "--limit"},
    "crawl": COMMON | {"--max-pages", "--max-depth", "--concurrency", "--delay-ms",
                       "--javascript", "--max-subrequests"},
}


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--binary", type=Path, required=True, help="Path to a trusted DashDOM executable")
    parser.add_argument("--cpu-seconds", type=int, default=10, help="CPU seconds per process (1–300)")
    parser.add_argument("--memory-mib", type=int, default=1024, help="Virtual memory MiB per process (64–8192)")
    parser.add_argument("--wall-seconds", type=int, default=30, help="Elapsed time for this job (1–900)")
    parser.add_argument("command", choices=OPTIONS)
    parser.add_argument("url")
    parser.add_argument("options", nargs=argparse.REMAINDER, help="DashDOM read or crawl flags")
    args = parser.parse_args(argv)
    if not (1 <= args.cpu_seconds <= 300 and 64 <= args.memory_mib <= 8192 and
            1 <= args.wall_seconds <= 900):
        parser.error("limits outside supported ranges")
    try:
        url = urlsplit(args.url)
        valid = (args.url.isprintable() and args.url == args.url.strip()
                 and url.scheme in ("http", "https") and url.hostname and url.username is None)
    except ValueError:
        valid = False
    if not valid:
        parser.error("expected an HTTP(S) URL without credentials")
    for token in args.options:
        if token.startswith("-") and token.partition("=")[0] not in OPTIONS[args.command]:
            parser.error("unsupported DashDOM option")
    return args


def execute(args):
    # Apply limits inside a fresh interpreter, never in the supervising process.
    import resource
    for kind, requested in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_CPU, args.cpu_seconds),
                            (resource.RLIMIT_AS, args.memory_mib * 1024 * 1024)):
        soft, hard = resource.getrlimit(kind)
        cap = min(value for value in (soft, hard, requested) if value != resource.RLIM_INFINITY)
        resource.setrlimit(kind, (cap, cap))
    binary = str(args.binary.resolve(strict=True))
    os.execv(binary, [binary, args.command, args.url, *args.options])


def supervise(argv, seconds):
    interrupted = 0

    def stop(signum, _frame):
        nonlocal interrupted
        interrupted = signum

    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, stop)
    deadline = time.monotonic() + seconds
    child = subprocess.Popen(
        [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()), "--apply", *argv],
        stdin=subprocess.DEVNULL, start_new_session=True,
        # Prevent per-CPU thread stacks from reserving most of the address
        # space on large machines. Keep an explicit operator setting.
        env={"TOKIO_WORKER_THREADS": "2", **os.environ},
    )
    timed_out = False
    try:
        # Keep the group leader waitable until cleanup, so its ID cannot be reused.
        while not interrupted:
            if os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            time.sleep(min(0.02, remaining))
    finally:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        finally:
            status = child.wait()
    if interrupted:
        return 128 + interrupted
    if timed_out:
        print("DashDOM exceeded the wall time limit", file=sys.stderr)
        return 124
    return 128 - status if status < 0 else status


def main(argv):
    if not sys.platform.startswith("linux"):
        print("This process limiter requires Linux", file=sys.stderr)
        return 125
    child = sys.flags.isolated and sys.flags.no_site and argv[:1] == ["--apply"]
    args = arguments(argv[1:] if child else argv)
    try:
        if child:
            execute(args)
        return supervise(argv, args.wall_seconds)
    except (OSError, ValueError, MemoryError):
        print("Cannot run DashDOM with the requested limits", file=sys.stderr)
        return 125


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
