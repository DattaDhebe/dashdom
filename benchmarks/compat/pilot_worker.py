"""Rehearse the worker side of the pilot on fixed loopback fixtures only.

This harness cannot accept a remote URL, a study ticket or a user-supplied
document. It shares scoring and measurement rules with the pilot. Rehearsal
records cannot close a journal slot.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_roster
import lightpanda_control as lp
import pilot_journal as journal
import protocol_smoke as smoke
from roster import digest, fields, pin, require, unique, BOUND

pilot = journal.pilot
KIND = "offline-pilot-worker-v1"
CASES = {"external": "pass", "initial": "control", "denied": "requests", "throws": "script_error"}
EXPECTED = "G24"
CONTROL = ["/control", smoke.digest(b"<!doctype html><body></body>")]
SCRIPT = ["/task.js", smoke.digest(lp.SET.encode())]
DENIED = ["denied", smoke.digest(b"")]


def plan():
    return {case: dict(document=smoke.digest(lp.source(case)), scripts=[SCRIPT] if case == "external" else [],
                       expected=EXPECTED, decision=decision) for case, decision in CASES.items()}


class DashDOM(smoke.Worker):
    error = False

    def read(self):
        # The shared MCP client raises on isError and discards structuredContent.
        # Before forwarding a failed reply, retain just the typed script signal.
        try:
            for line in self.proc.stdout:
                if b'"isError"' in line:
                    result = json.loads(line, object_pairs_hook=unique).get("result", {})
                    if result.get("isError") is True:
                        info = result.get("structuredContent", {}).get("diagnostic", {})
                        self.error |= info.get("code") == "javascript" and info.get("stage") == "script"
                self.replies.put(line)
        finally:
            self.replies.put(None)


class Chromium(smoke.Chrome):
    """Observe load and exception events even while waiting for command replies."""
    error = loaded = False

    def receive(self):
        message = super().receive()
        if getattr(self, "session", None) and message.get("sessionId") == self.session:
            self.error |= message.get("method") == "Runtime.exceptionThrown"
            self.loaded |= message.get("method") == "Page.loadEventFired"
        return message


def read(worker, engine, base, body, scripted):
    url = base + "/page"
    if engine == "dashdom":
        options = {"idle_ms": pilot.QUIET_MS} if scripted else {}
        reply = worker.call("dashdom_navigate", url=url, view="text", javascript=scripted, **options)
        require(reply["url"] == url, "Unexpected destination")
        reply = worker.call("dashdom_extract", selector="body output.departure", text_only=True, limit=2)
        return reply["texts"]

    inert = "(" + lp.SELECT + ")(new DOMParser().parseFromString(" + json.dumps(body.decode()) + ",'text/html'))"
    if engine == "lightpanda":
        status = lp.tool(worker, "goto", url=url if scripted else base + "/control",
                         waitUntil="load", timeout=80000)
        require(status == "Navigated. HTTP 200 OK.", "Navigation incomplete")
        program = lp.READ if scripted else "return " + inert + ";"
        result = json.loads(lp.tool(worker, "evaluate", script=program, timeout=80000))
    else:
        if scripted:
            worker.loaded = False
            worker.send("Page.navigate", url=url)
            while not worker.loaded:
                worker.receive()
        program = "(async()=>{" + lp.READ + "})()" if scripted else inert
        result = worker.send("Runtime.evaluate", expression=program, awaitPromise=True,
                             returnByValue=True)["result"]["value"]
    if scripted:
        require(result["url"] == url, "Unexpected destination")
        return result["texts"]
    return result


def run_phase(binary, engine, body, scripted, *, deadline_ns=None, resource=None):
    # The static worker always exits before the timed worker starts. Even
    # a browser's disk profile and the local server are fresh each time.
    evidence = dict(status="failed", texts=[], calls=[], startup_ns=0, handshake_bytes=0,
                    response_bytes=0, clean=False, script_error=False, memory_samples=0,
                    peak_tree_rss_bytes=0)
    with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryFile() as errors, \
            lp.fixture(body, resource=resource) as (base, log):
        worker = sampler = None
        start = time.perf_counter_ns()
        deadline = start + 80_000_000_000 if deadline_ns is None else deadline_ns
        try:
            if start >= deadline:
                raise TimeoutError
            if engine == "chromium":
                worker = Chromium(binary, folder)
            else:
                client = DashDOM if engine == "dashdom" else smoke.Worker
                worker = client(engine, binary, errors)
            sampler = smoke.Memory(worker.proc.pid)
            worker.deadline = deadline
            worker.handshake()
            if engine == "chromium":
                worker.send("Runtime.enable")
            evidence.update(startup_ns=time.perf_counter_ns() - start, handshake_bytes=worker.bytes)
            worker.calls, worker.bytes = [], 0
            texts = read(worker, engine, base, body, scripted)
            require(type(texts) is list and all(s in ("Loading", EXPECTED) for s in texts),
                    "Unexpected fixture output")
            evidence.update(texts=texts, status="read")
        except TimeoutError:
            evidence["status"] = "timeout"
        except (LookupError, OSError, TypeError, RuntimeError, ValueError):
            pass  # Worker diagnostics and page text must not enter the record.
        finally:
            end = time.monotonic_ns()
            elapsed = time.perf_counter_ns() - start
            if start + elapsed > deadline:
                evidence["status"] = "timeout"
            if sampler:
                peak, count = sampler.finish()
                evidence.update(peak_tree_rss_bytes=peak, memory_samples=count)
            if worker:
                # Browser.close has its own CDP response. Keep it outside this read.
                if evidence["startup_ns"]:
                    evidence.update(calls=list(worker.calls), response_bytes=worker.bytes)
                else:
                    # A failed CDP initialization still contains commands.
                    # They are handshake traffic, never task replies.
                    evidence.update(startup_ns=elapsed, handshake_bytes=worker.bytes)
                try:
                    evidence["clean"] = worker.close()
                except (OSError, RuntimeError, LookupError, ValueError):
                    if worker.proc.poll() is None:
                        worker.proc.kill()
                        worker.proc.wait()
            if engine == "lightpanda":
                errors.seek(0)
                data = errors.read(65537)
                evidence["script_error"] = b"$scope=page_error " in data or len(data) > 65536
            elif worker:
                evidence["script_error"] = worker.error
    # Include late requests in the trace. A request at or after the read
    # invalidates the quiet interval, even if the extracted text matched.
    return dict(evidence, wall_ns=elapsed, requests=[[kind, sha] for _, kind, sha in log],
                quiet_ns=max(0, end - log[-1][0]) if log else 0)


def collect(paths, label, output):
    require(sys.platform == "linux" and [n for _, n in socket.if_nameindex()] == ["lo"],
            "Use a disconnected Linux guest")
    host = journal.inspect_host(label, paths)
    require(smoke.INTERVAL * 1000 == host["sample_ms"], "Different sampling interval")
    with output.open("xb") as target:
        def save(value):
            target.write(journal.encode(value))
            target.flush()
            os.fsync(target.fileno())

        save(dict(kind=KIND, host=host, uid=os.geteuid(), interfaces=["lo"], plan=plan(),
                  public_corpus_credit=0, started=pilot.probe.clock()))
        for case in CASES:
            body = lp.source(case)
            for engine in pilot.PINS:
                for phase in ("static", "scripted"):
                    start = pilot.probe.clock()
                    record = run_phase(paths[engine], engine, body, phase == "scripted")
                    save(dict(case=case, engine=engine, phase=phase, start=start, finish=pilot.probe.clock(),
                              document_sha256=smoke.digest(body), **record))


def verify_phase(row, case, engine, phase, since):
    fields(row, ["case", "engine", "phase", "start", "finish", "document_sha256", "status", "texts",
                 "calls", "startup_ns", "handshake_bytes", "response_bytes", "clean", "script_error",
                 "memory_samples", "peak_tree_rss_bytes", "wall_ns", "requests", "quiet_ns"])
    begin, end = map(pilot.timepoint, (row["start"], row["finish"]))
    require((row["case"], row["engine"], row["phase"]) == (case, engine, phase) and since <= begin <= end,
            "Missing, reordered or overlapping phase")
    require(row["document_sha256"] == smoke.digest(lp.source(case)), "Different document")
    require(row["status"] in ("read", "failed", "timeout") and type(row["script_error"]) is bool
            and type(row["texts"]) is list and all(t in ("Loading", EXPECTED) for t in row["texts"])
            and type(row["calls"]) is list and all(isinstance(c, str) for c in row["calls"])
            and type(row["requests"]) is list, "Invalid worker observation")
    for entry in row["requests"]:
        require(type(entry) is list and len(entry) == 2 and entry[0] in ("/control", "/page", "/task.js", "denied")
                and (entry[0] != "denied" or entry == DENIED), "Invalid resource trace")
        pin(entry[1])
    data = {k: row[k] for k in ("wall_ns", "startup_ns", "quiet_ns", "handshake_bytes", "calls",
                                "response_bytes", "clean", "memory_samples", "peak_tree_rss_bytes")}
    data["mcp_calls"] = None if engine == "chromium" else len(row["calls"])
    complete = pilot.metrics(dict(engine=engine, metrics=data), (end - begin).total_seconds())
    if row["status"] == "read":
        require(row["startup_ns"] and row["handshake_bytes"]
                and row["calls"] == pilot.COMMANDS[engine][int(phase == "scripted")],
                "Missing or mixed commands")
    return end, data if complete else None


def classify(case, engine, static, scripted, measurements):
    document = ["/page", scripted["document_sha256"]]
    control = {"dashdom": [document], "lightpanda": [CONTROL], "chromium": []}[engine]
    wanted = [document, *plan()[case]["scripts"]]
    trace = scripted["requests"]
    inputs = dict(static_sha256=static["document_sha256"], responses=[sha for _, sha in trace]) if trace else None
    issue = None
    for row in (static, scripted):
        if row["status"] == "timeout":
            issue = "timeout"
            break
        if row["script_error"] or row["status"] != "read":
            issue = "script_error" if row["script_error"] else "failed"
            break
    if not issue and (static["requests"] != control or trace != wanted):
        issue = "requests"
    if not issue and static["texts"] != [lp.CASES[case][0]]:
        issue = "wrong_initial_state"
    if not issue:
        issue = pilot.scripted_issue(engine, measurements) if measurements else "incomplete"
    task = dict(after=EXPECTED, documents=1, subrequests=len(wanted) - 1)
    if issue:
        observation = {"result": issue if issue in pilot.r.FAILED else "partial"}
    else:
        observation = collect_roster.observation(task, static["texts"], scripted["texts"], 200, 1, len(trace) - 1)
    state = pilot.r.outcome("scripted", task, observation)
    fingerprint, state = pilot.input_identity(dict(inputs=inputs, observation=observation), state)
    return dict(case=case, engine=engine, outcome=issue or state, observation=observation,
                inputs=inputs, input_sha256=fingerprint, metrics=measurements)


def replay(path):
    with path.open("rb") as stream:
        raw = stream.read(BOUND + 1)
    require(0 < len(raw) <= BOUND, "Invalid recording size")
    header, *rows = [json.loads(line, object_pairs_hook=unique) for line in raw.splitlines()]
    fields(header, ["kind", "host", "uid", "interfaces", "plan", "public_corpus_credit", "started"])
    require(header["kind"] == KIND and header["interfaces"] == ["lo"] and smoke.integer(header["uid"], 1)
            and digest(header["plan"]) == digest(plan()) and type(header["public_corpus_credit"]) is int
            and header["public_corpus_credit"] == 0, "Wrong offline plan")
    pilot.host_digest(header["host"])
    since = pilot.timepoint(header["started"])
    require(len(rows) == 2 * len(CASES) * len(pilot.PINS), "Incomplete or repeated worker schedule")
    results = []
    records = iter(rows)
    for case in CASES:
        for engine in pilot.PINS:
            static, scripted = next(records), next(records)
            since, control = verify_phase(static, case, engine, "static", since)
            since, measure = verify_phase(scripted, case, engine, "scripted", since)
            results.append(classify(case, engine, static, scripted, measure if control else None))
    # This is a worker exercise with deliberate failures, never a speed comparison.
    return dict(kind=KIND, started=header["started"], public_corpus_credit=0, host_sha256=digest(header["host"]),
                checks=results, matched=sum(x["outcome"] == CASES[x["case"]] for x in results),
                total=len(results), timing_withheld=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--out", type=Path)
    cli.add_argument("--host")
    for name in pilot.PINS:
        cli.add_argument("--" + name, type=Path)
    args = cli.parse_args()
    if args.out:
        if not args.host or not all(getattr(args, name) for name in pilot.PINS):
            cli.error("Supply the host description and three pinned workers")
        collect({key: getattr(args, key).resolve(strict=True) for key in pilot.PINS}, args.host, args.out)
    print(json.dumps(replay(args.out or args.check), indent=2))
