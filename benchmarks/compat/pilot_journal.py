"""Reserve first attempts and retain their outcomes. This tool never opens a URL."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch_pilot as pilot
from roster import digest, fields, read, require


def publish(path, data):
    """Flush before making a complete record visible. Never overwrite an existing slot."""
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp, path)
        if sys.platform == "linux":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        temp.unlink()


def encode(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def failure(start, end):
    elapsed = (pilot.timepoint(end) - pilot.timepoint(start)).total_seconds()
    return dict(observation={"result": "timeout" if elapsed > 80 else "failed"}, inputs=None, metrics=None)


def checkpoint(folder):
    """Recheck the complete ordered prefix, including any start without a reply."""
    marker = read(folder / "registration.json")
    require(pilot.host_digest(read(folder / "host.json")) == marker["host_sha256"], "Host record changed")
    files = {p.name for p in folder.glob("slot-*")}
    rows, pending = [], None
    for i, key in enumerate(pilot.schedule(), 1):
        start, done = f"slot-{i:02}-start.json", f"slot-{i:02}-end.json"
        if start not in files:
            break
        files.remove(start)
        entry = read(folder / start)
        fields(entry, [*key, "registration", "start", "previous"])
        require(entry["previous"] == digest(rows), "Previous attempts changed")
        pending = entry
        if done not in files:
            break
        files.remove(done)
        row = read(folder / done)
        require(all(digest(row.get(k)) == digest(v) for k, v in entry.items() if k != "previous"),
                "Result differs from start")
        rows.append(row)
        pending = None
    require(not files, "Gaps or unexpected attempts")
    pilot.validate_prefix(rows + ([provisional(pending)] if pending else []), marker)
    return marker, rows, pending


def provisional(entry):
    key = {k: v for k, v in entry.items() if k != "previous"}
    return dict(key, finish=entry["start"], **failure(entry["start"], entry["start"]))


def operate(folder, operation, *, reviews=None, rehearsals=None, response=None, interrupted=None):
    marker, rows, pending = checkpoint(folder)
    raw = folder / "raw.jsonl"
    if operation == "status":
        if raw.exists():
            pilot.classify(rows, marker)
            expected = b"".join(map(encode, rows))
            with raw.open("rb") as stream:
                require(stream.read(len(expected) + 1) == expected, "Export differs from journal")
        return dict(retained=len(rows), pending=digest(pending) if pending else None,
                    exported=raw.exists())
    require(not raw.exists() and not (folder / "report.json").exists(), "Already exported")
    if operation == "export":
        require(pending is None, "Unfinished attempt")
        pilot.classify(rows, marker)  # Requires all 30, including failures.
        publish(raw, b"".join(map(encode, rows)))
        return dict(exported=len(rows))
    number = len(rows) + 1
    if operation == "begin":
        require(pending is None, "Retain the pending attempt before continuing")
        plan = list(pilot.schedule())
        require(number <= len(plan), "Schedule exhausted")
        require(reviews and rehearsals and pilot.qualify(reviews, rehearsals) == marker["reviews"],
                "Missing or changed reviews or rehearsals")
        entry = dict(plan[number - 1], registration=digest(marker), previous=digest(rows),
                     start=pilot.probe.clock())
        # Validate the start time and per-origin delay *before* reserving a slot.
        pilot.validate_prefix([*rows, provisional(entry)], marker)
        publish(folder / f"slot-{number:02}-start.json", encode(entry))
        return dict(ticket=digest(entry), **entry)

    require(operation in ("finish", "interrupt") and pending is not None, "No pending attempt")
    end = pilot.probe.clock()
    if operation == "interrupt":
        require(interrupted == digest(pending), "Wrong interruption ticket")
        data = failure(pending["start"], end)
    else:
        fields(response, ["ticket", "observation", "inputs", "metrics"])
        require(response["ticket"] == digest(pending), "Different attempt ticket")
        data = {k: v for k, v in response.items() if k != "ticket"}
    row = dict(provisional(pending), finish=end, **data)
    pilot.validate_prefix([*rows, row], marker)
    publish(folder / f"slot-{number:02}-end.json", encode(row))
    return dict(retained=number, result=row["observation"]["result"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("folder", type=Path)
    mode = cli.add_mutually_exclusive_group(required=True)
    for name in ("status", "begin", "export"):
        mode.add_argument("--" + name, action="store_const", dest="operation", const=name)
    mode.add_argument("--finish", type=Path, help="Private JSON response with the current ticket")
    mode.add_argument("--interrupt", metavar="TICKET", help="Retain a failed or timed-out attempt")
    cli.add_argument("--reviews", type=Path)
    cli.add_argument("--rehearsals", type=Path)
    args = cli.parse_args()
    op = args.operation or ("finish" if args.finish else "interrupt")
    print(json.dumps(operate(args.folder, op, reviews=args.reviews, rehearsals=args.rehearsals,
                             response=read(args.finish) if args.finish else None, interrupted=args.interrupt)))
