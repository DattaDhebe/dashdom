"""Try one anonymous, read-only JavaScript workflow before registering a study.

Offline by default. Live trials require the full collector's Linux isolation.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_roster as collector
import roster as r
from roster import require


FORMAT = "dashdom-scripted-preflight-v1"
REVISIT_SECONDS = 60


def candidate(task):
    row = r.candidate(task, "scripted")
    require(row["documents"] == 1, "References require a direct document")
    collector.wire_url(row)
    return row


def identify(paths):
    """Record the operator-supplied executables before visiting any website."""
    engines = {}
    for engine in r.ENGINES:
        path = paths[engine]
        identity = collector.identity(path)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        version = subprocess.run([path, "--version"], capture_output=True, timeout=15,
                                 check=True, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
        labels = {"dashdom": rb"dashdom", "chrome": rb"Google Chrome(?: for Testing)?",
                  "edge": rb"Microsoft Edge", "firefox": rb"Mozilla Firefox"}
        # Some Linux Edge builds append their channel as the literal word "unknown".
        suffix = rb"(?: unknown)?" if engine == "edge" else b""
        match = re.fullmatch(labels[engine] + rb" ([0-9]+(?:\.[0-9]+){1,3})" + suffix + rb"\s*",
                             version.stdout)
        if not match or collector.identity(path) != identity:
            raise collector.PreflightError(f"{engine} binary or version could not be pinned")
        engines[engine] = dict(binary_sha256=digest, version=match[1].decode("ascii"))
    r.engine_identities(engines)
    return engines


def header(row, revision, engines):
    r.pin(revision, 40)
    r.engine_identities(engines)
    return dict(format=FORMAT, task_sha256=r.digest(row), revision=revision,
                engines=engines, script_policy="strict", public_corpus_credit=0)


def clock():
    return datetime.now(timezone.utc).isoformat()


def inspect(row, report):
    """Only exact and complete observations can qualify a candidate for review."""
    start = header(row, report["revision"], report["engines"])
    r.fields(report, set(start) | {"attempts"})
    require(r.digest(start) == r.digest({key: report[key] for key in start}), "Mismatched rehearsal")
    attempts = report["attempts"]
    require(isinstance(attempts, list) and len(attempts) == len(r.ENGINES), "Incomplete trial")
    outcomes = {}
    prior = None
    now = datetime.now(timezone.utc)
    # Every GET after robots is paced. A settled result must also include
    # the final quiet interval. Site rules may increase the required wait.
    options = r.live.OPTIONS
    delay_ms = int(options[options.index("--delay-ms") + 1])
    quiet_ms = int(options[options.index("--idle-ms") + 1])
    minimum = timedelta(milliseconds=delay_ms * (row["documents"] + row["subrequests"]) + quiet_ms)
    for name, attempt in zip(r.ENGINES, attempts, strict=True):
        r.fields(attempt, {"engine", "started", "finished", "observation"})
        require(attempt["engine"] == name, "Unexpected order")
        begin, end = (datetime.fromisoformat(attempt[key]) for key in ("started", "finished"))
        require(begin.tzinfo == end.tzinfo == timezone.utc and begin <= end <= now and
                (prior is None or (begin - prior).total_seconds() >= REVISIT_SECONDS), "Invalid trial timing")
        prior = end
        outcomes[name] = r.outcome("scripted", row, attempt["observation"])
        if outcomes[name] == "pass":
            require(minimum <= end - begin <= timedelta(seconds=r.live.TIMEOUT), "Invalid successful trial duration")
    return dict(outcomes=outcomes, ready_for_review=all(v == "pass" for v in outcomes.values()),
                public_corpus_credit=0)


def check_workers(attempt):
    """Pass no task. The isolated workers stop before constructing a site transport."""
    for engine in r.ENGINES:
        if attempt(engine, None) != {"ready": True}:
            raise collector.PreflightError(f"{engine} isolation or version check failed")


def rehearse(row, revision, engines, attempt, save):
    report = dict(header(row, revision, engines), attempts=[])
    check_workers(attempt)
    for engine in r.ENGINES:
        if report["attempts"]:
            time.sleep(REVISIT_SECONDS)
        entry = dict(engine=engine, started=clock(), finished=None, observation={"result": "failed"})
        report["attempts"].append(entry)
        save(report)
        result = attempt(engine, row)
        r.outcome("scripted", row, result)
        entry.update(finished=clock(), observation=result)
        save(report)
        print("Checked", engine, flush=True)
    return report


def prepare(paths):
    engines = identify(paths)
    pins = dict(engines=engines)
    identities = collector.verify(pins, paths)

    def attempt(engine, task):
        executable = paths[engine]
        require(collector.identity(executable) == identities[engine], "Executable changed")
        result = collector.invoke(engine, executable, engines[engine]["version"], task)
        require(collector.identity(executable) == identities[engine], "Executable changed")
        return result

    def recheck():
        require(collector.verify(pins, paths) == identities, "Executable changed")

    return engines, attempt, recheck


def check_host(args):
    require(sys.platform == "linux" and os.geteuid() != 0, "Requires non-root Linux")
    paths = {engine: getattr(args, engine).resolve(strict=True) for engine in r.ENGINES}
    engines, attempt, recheck = prepare(paths)
    check_workers(attempt)
    recheck()
    return dict(workers=engines, public_corpus_credit=0, study_visits=0)


def live(args, row):
    require(sys.platform == "linux" and os.geteuid() != 0, "Requires non-root Linux")
    import fcntl
    paths = {engine: getattr(args, engine).resolve(strict=True) for engine in r.ENGINES}
    path = args.output
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not path.is_symlink() and not path.exists(), "Output already exists")
        engines, attempt, recheck = prepare(paths)
        report = rehearse(row, args.revision, engines, attempt, lambda state: collector.persist(path, state))
        recheck()
        saved = r.read(path)
        require(saved == report, "Saved trial differs")
        return saved
    finally:
        os.close(directory)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("task", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", type=Path)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--check-host", action="store_true", help="Test four isolated workers without a study URL")
    parser.add_argument("--revision")
    parser.add_argument("--output", type=Path)
    for engine in r.ENGINES:
        parser.add_argument("--" + engine, type=Path)
    args = parser.parse_args(argv)
    try:
        paths = [getattr(args, engine) for engine in r.ENGINES]
        if args.check_host:
            require(all(paths) and args.task is None and args.output is None and args.revision is None,
                    "Supply only the four browser paths for a host check")
            print(json.dumps(check_host(args), sort_keys=True))
            return 0
        require(args.task and all((value is not None) == args.live for value in [args.output, args.revision, *paths]),
                "Invalid task or live options")
        row = candidate(r.read(args.task))
        if not args.live and not args.check:
            print(json.dumps(dict(format=FORMAT, task_sha256=r.digest(row), public_corpus_credit=0)))
            return 0
        report = live(args, row) if args.live else r.read(args.check)
        summary = inspect(row, report)
        print(json.dumps(summary, sort_keys=True))
        return int(not summary["ready_for_review"])
    except collector.PreflightError as error:
        parser.error(str(error))
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, OSError,
            AttributeError, RecursionError, subprocess.SubprocessError):
        parser.error("Invalid task, evidence, executable or preflight environment")


if __name__ == "__main__":
    sys.exit(main())
