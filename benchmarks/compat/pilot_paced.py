"""Measure broker pacing and worker replies in a disconnected Linux guest.

Only the bundled documents and script are available. No external URLs, study
tickets, registration files or network backends are accepted by this command.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import socket
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pilot_worker as worker
import roster_reference as reference
from roster import BOUND, digest, fields, require, unique

pilot, lp, smoke = worker.pilot, worker.lp, worker.smoke
FORMAT = "offline-paced-reads-v1"
ORIGIN = "https://fixture.invalid"
RULES = b"User-agent: *\nCrawl-delay: 2.5\nDisallow: /denied\n"
EXPECTED = {"external": "pass", "initial": "control", "denied": "denied", "throws": "partial"}


def decode(response):
    return base64.b64decode(response["body"], validate=True)


class Fixture(reference.RequestPolicy):
    """Use a fixed in-memory origin behind the same policy as the study broker."""

    def __init__(self, case, deadline):
        self.case, self.deadline = case, deadline
        self.gaps, self.responses, self.denials = [], [], 0
        self.previous = time.monotonic_ns()  # The rules are already in memory.
        # Allow one attempted GET in the denial case so the robots decision
        # is exercised. The denied resource must never reach load().
        row = dict(id="fixture.invalid", url=ORIGIN + "/page", language="en", documents=1,
                   subrequests=int(case in ("external", "denied")))
        super().__init__(row, 200, "text/plain", RULES)

    def load(self, path, kind):
        start = time.monotonic_ns()
        gap = pilot.request_gap(kind, self.rules, path, self.previous, start)
        require(gap["waited_ns"] >= gap["minimum_ns"], "Short request gap")
        if time.perf_counter_ns() >= self.deadline:
            raise TimeoutError
        if path == "/page" and kind == "document" and not self.responses:
            payload, mime = lp.source(self.case), "text/html"
        else:
            require(self.case == "external" and path == "/task.js" and kind == "script",
                    "Unplanned fixture request")
            payload, mime = lp.SET.encode(), "text/javascript"
        result = {"headers": {"content-type": mime}, "body": base64.b64encode(payload).decode("ascii")}
        self.previous = time.monotonic_ns()
        self.responses.append(smoke.digest(payload))
        self.gaps.append(gap)
        return result

    def serve(self, path):
        # The two known fixture paths specify the resource type. This does
        # not infer a resource type for an arbitrary page.
        try:
            require(path in ("/task.js", "/denied"), "Unknown fixture path")
            kind = "script" if path == "/task.js" else "fetch"
            reply = self.resource(dict(url=ORIGIN + path, method="GET", resource=kind))
            return decode(reply), reply["headers"]["content-type"], 200
        except reference.collect.Unavailable as error:
            if str(error) == "robots_denied":
                self.denials += 1
        except (ValueError, TimeoutError):
            pass
        return b"", "text/plain", 403


def collect(paths, label, output):
    require(sys.platform == "linux" and [n for _, n in socket.if_nameindex()] == ["lo"],
            "Use a disconnected Linux guest")
    host = worker.journal.inspect_host(label, paths)
    require(smoke.INTERVAL * 1000 == host["sample_ms"], "Different sampling interval")
    with output.open("xb") as target:
        def save(record):
            target.write(worker.journal.encode(record))
            target.flush()
            os.fsync(target.fileno())

        save(dict(kind=FORMAT, host=host, uid=os.geteuid(), interfaces=["lo"], public_corpus_credit=0,
                  started=pilot.probe.clock(), plan=worker.plan(), rules_sha256=smoke.digest(RULES)))
        for case in EXPECTED:
            for engine in pilot.PINS:
                save(dict(case=case, engine=engine, start=pilot.probe.clock()))
                deadline = time.perf_counter_ns() + host["deadline_s"] * 10**9
                broker = Fixture(case, deadline)
                body = decode(broker.html)
                for phase in ("static", "scripted"):
                    scripted = phase == "scripted"
                    start = pilot.probe.clock()
                    row = worker.run_phase(paths[engine], engine, body, scripted, deadline_ns=deadline,
                                           resource=broker.serve if scripted else None)
                    save(dict(case=case, engine=engine, phase=phase, start=start, finish=pilot.probe.clock(),
                              document_sha256=smoke.digest(body), **row))
                save(dict(case=case, engine=engine, finish=pilot.probe.clock(), denials=broker.denials,
                          responses=broker.responses, gaps=broker.gaps))


def replay_attempt(case, engine, rows, since):
    start, static, scripted, finish = rows
    fields(start, ["case", "engine", "start"])
    fields(finish, ["case", "engine", "finish", "responses", "gaps", "denials"])
    require(all((row["case"], row["engine"]) == (case, engine) for row in (start, finish)),
            "Different fixture or engine")
    begin, end = pilot.timepoint(start["start"]), pilot.timepoint(finish["finish"])
    require(begin >= since, "Overlapping reads")
    middle, control = worker.verify_phase(static, case, engine, "static", begin)
    last, measured = worker.verify_phase(scripted, case, engine, "scripted", middle)
    require(last <= end, "Attempt closed before its read")
    check = worker.classify(case, engine, static, scripted, measured if control else None)
    supplied, gaps = finish["responses"], finish["gaps"]
    expected = [worker.plan()[case]["document"]] + [sha for _, sha in worker.plan()[case]["scripts"]]
    require(isinstance(supplied, list) and 1 <= len(supplied) <= len(expected)
            and supplied == expected[:len(supplied)] and type(gaps) is list and len(gaps) == len(supplied),
            "Unexpected broker responses")
    # Bound each wait to the time it could have occupied. In particular,
    # static processing time cannot be credited to the first request.
    first_window = pilot.timepoint(static["start"]) - begin
    for i, gap in enumerate(gaps):
        path, kind = ("/task.js", "script") if i else ("/page", "document")
        fields(gap, ["kind", "minimum_ns", "waited_ns"])
        expected_gap = pilot.request_gap(kind, RULES, path, 0, gap["waited_ns"])
        require(digest(expected_gap) == digest(gap), "Fixture policy mismatch")
        # The cached document was supplied before the static worker, while
        # the script must have arrived before the scripted quiet window.
        available = ((last - begin).total_seconds() if i else first_window.total_seconds())
        window_ns = round(available * 1e9) - (scripted["quiet_ns"] if i else 0)
        require(gap["waited_ns"] <= window_ns + 1000, "Gap outside the recording")
        if i and scripted["status"] == "read" and scripted["requests"] == [
                ["/page", expected[0]], worker.SCRIPT]:
            require(scripted["wall_ns"] - scripted["startup_ns"] - scripted["quiet_ns"] >= gap["minimum_ns"],
                    "Script delay outside the timed read")
    denied = finish["denials"]
    require(type(denied) is int and denied in (0, 1)
            and (not denied or case == "denied" and worker.DENIED in scripted["requests"]),
            "Unexpected denial")
    complete = supplied == expected
    if denied and check["outcome"] == "requests":
        check["observation"] = {"result": "denied"}
    elif not complete and check["outcome"] == "pass":
        raise ValueError("Script was not supplied by the broker")
    item = dict(engine=engine, metrics=check["metrics"], observation=check["observation"],
                inputs=dict(static_sha256=static["document_sha256"], responses=supplied, gaps=gaps))
    duration = (end - begin).total_seconds()
    if duration > 80:
        item["observation"] = {"result": "timeout"}
    task = dict(documents=1, subrequests=len(expected) - 1, after=worker.EXPECTED)
    outcome, fingerprint, sampled = pilot.check_attempt(task, item, duration)
    matched = (outcome == EXPECTED[case] and check["outcome"] == worker.CASES[case]
               and complete and sampled and fingerprint is not None and denied == int(case == "denied"))
    return end, dict(case=case, **item, outcome=outcome, decision=check["outcome"],
                     input_sha256=fingerprint, matched=matched)


def replay(path):
    with path.open("rb") as stream:
        raw = stream.read(BOUND + 1)
    require(0 < len(raw) <= BOUND, "Invalid recording size")
    rows = [json.loads(line, object_pairs_hook=unique) for line in raw.splitlines()]
    require(len(rows) == 1 + 4 * len(EXPECTED) * len(pilot.PINS), "Incomplete or repeated schedule")
    header = rows.pop(0)
    fields(header, ["kind", "host", "uid", "interfaces", "public_corpus_credit", "started",
                    "plan", "rules_sha256"])
    require(header["kind"] == FORMAT and header["interfaces"] == ["lo"] and smoke.integer(header["uid"], 1)
            and digest(header["plan"]) == digest(worker.plan()) and header["rules_sha256"] == smoke.digest(RULES)
            and type(header["public_corpus_credit"]) is int and header["public_corpus_credit"] == 0,
            "Different policy or schedule")
    host = pilot.host_digest(header["host"])
    since = pilot.timepoint(header["started"])
    checks = []
    for case in EXPECTED:
        for engine in pilot.PINS:
            since, check = replay_attempt(case, engine, rows[:4], since)
            del rows[:4]
            checks.append(check)
    return dict(kind=FORMAT, started=header["started"], public_corpus_credit=0, host_sha256=host,
                checks=checks, total=len(checks), matched=sum(x["matched"] for x in checks),
                timing_withheld=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--check", type=Path)
    cli.add_argument("--host")
    for name in pilot.PINS:
        cli.add_argument("--" + name, type=Path)
    args = cli.parse_args()
    if args.out:
        if not args.host or not all(getattr(args, name) for name in pilot.PINS):
            cli.error("Supply the host description and three pinned workers")
        collect({name: getattr(args, name).resolve(strict=True) for name in pilot.PINS}, args.host, args.out)
    print(json.dumps(replay(args.out or args.check), indent=2))
