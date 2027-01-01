"""Test proposed pilot answers with pinned sources in a disconnected Linux VM.

No URLs are accepted. The pilot registration and the live studies are untouched.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pilot_journal as journal
import pilot_lp_source as panda
from protocol_smoke import Chrome, Worker, digest, require

pilot = journal.pilot
SOURCES = {
    "wpt.live": ("aeaa77ce3ee68f5ddcc23f7df3d6e3ca223f8a1bfaa2d7ca91ec400e700dae85",
                 "x", "Three Two", "Three Two One"),
    "js.cx": ("9e66df8bca0756be5f2620a4e0170ddb1f462e31257638c64c8ea63ba8d8e722",
              "container", "", "Fish trout salmon Tree Huge sequoia oak Flowering apple tree magnolia"),
}
SAVED = pilot.RESULTS / "launch/pilot-control/examples.jsonl"


def selector(site):
    return pilot.r.target_selector({"target_id": SOURCES[site][1]})


def chromium(worker, url, target, html):
    # Parse the same UTF-8 bytes in a separate, inert document on about:blank.
    select = panda.SELECT.replace(json.dumps(panda.TARGET), json.dumps(target))
    initial = "(" + select + ")(new DOMParser().parseFromString(" + json.dumps(html) + ",'text/html'))"
    before = worker.send("Runtime.evaluate", expression=initial, returnByValue=True)["result"]["value"]
    worker.send("Page.navigate", url=url)
    while True:
        event = worker.receive()
        if event.get("sessionId") == worker.session and event.get("method") == "Page.loadEventFired":
            break
    read = "(async()=>{" + panda.lp.READ.replace(panda.lp.SELECT, select) + "})()"
    after = worker.send("Runtime.evaluate", expression=read, awaitPromise=True, returnByValue=True)["result"]["value"]
    require(after["url"] == url, "Unexpected destination")
    return before, after["texts"]


def native(worker, url, target):
    def read(enabled):
        options = dict(javascript=enabled, view="text")
        if enabled:
            options["idle_ms"] = 300
        page = worker.call("dashdom_navigate", url=url, **options)
        require(page["url"] == url, "Unexpected destination")
        reply = worker.call("dashdom_extract", selector=target, limit=2)
        return [item["text"] for item in reply["elements"]]

    return read(False), read(True)


def observe(engine, binary, body, target):
    if engine == "lightpanda":
        return panda.observe(binary, body, target)
    with tempfile.TemporaryDirectory() as profile, panda.lp.fixture(body) as (base, log):
        worker = Chrome(binary, profile) if engine == "chromium" else Worker(engine, binary, subprocess.DEVNULL)
        try:
            worker.deadline = time.perf_counter_ns() + 10_000_000_000
            worker.handshake()
            worker.calls = []
            worker.bytes = 0
            url = base + "/page"
            if engine == "chromium":
                before, after = chromium(worker, url, target, body.decode("utf8"))
            else:
                before, after = native(worker, url, target)
            row = dict(before=before, after=after, calls=list(worker.calls), reply_bytes=worker.bytes,
                       static_sha256=digest(body), requests=[[kind, sha] for _, kind, sha in log])
        finally:
            closed = worker.close()
    return dict(row, clean=closed)


def decision(site, engine, row):
    sha, _, before, after = SOURCES[site]
    if "failure" in row:
        return "failed"
    if engine == "lightpanda":
        return panda.classify(row, sha, dict(before=[before], after=[after]))
    requests, commands = (
        (2, ["dashdom_navigate", "dashdom_extract"] * 2) if engine == "dashdom"
        else (1, ["Runtime.evaluate", "Page.navigate", "Runtime.evaluate"]))
    if row["calls"] != commands or not pilot.smoke.integer(row["reply_bytes"], 1):
        return "incomplete"
    if row["clean"] is not True:
        return "incomplete"
    if row["static_sha256"] != sha or row["requests"] != [["/page", sha]] * requests:
        return "unmatched_input"
    if row["before"] != [before]:
        return "wrong_initial_state"
    return "scripted" if row["after"] == [after] else "miss"


def collect(folder, out, paths, host):
    require(sys.platform == "linux" and [i[1] for i in socket.if_nameindex()] == ["lo"],
            "Use a disconnected Linux guest")
    bodies = {site: (folder / (site + ".html")).read_bytes() for site in SOURCES}
    require(all(digest(body) == SOURCES[site][0] for site, body in bodies.items()), "Different source")
    machine = journal.inspect_host(host, paths)
    with out.open("xb") as stream:
        def save(row):
            stream.write(journal.encode(row))
            stream.flush()
            os.fsync(stream.fileno())

        save(dict(kind="offline-examples", interfaces=["lo"], uid=os.geteuid(), host=machine,
                  started=pilot.probe.clock(), sources=pilot.r.digest(SOURCES)))
        for site, body in bodies.items():
            for name, binary in paths.items():
                try:
                    row = observe(name, binary, body, selector(site))
                except (LookupError, OSError, RuntimeError, TypeError, ValueError) as exc:
                    row = {"failure": type(exc).__name__}
                save(dict(site=site, engine=name, observation=row, outcome=decision(site, name, row)))


def replay(path):
    with path.open("rb") as stream:
        raw = stream.read(pilot.r.BOUND + 1)
    require(len(raw) <= pilot.r.BOUND, "Oversize evidence")
    header, *rows = [json.loads(line, object_pairs_hook=pilot.r.unique) for line in raw.splitlines()]
    pilot.timepoint(header["started"])
    pilot.host_digest(header["host"])
    require(header["kind"] == "offline-examples" and header["interfaces"] == ["lo"]
            and pilot.smoke.integer(header["uid"], 1) and header["sources"] == pilot.r.digest(SOURCES),
            "Wrong source set or environment")
    plan = [(site, engine) for site in SOURCES for engine in pilot.PINS]
    require([(item["site"], item["engine"]) for item in rows] == plan, "Missing or reordered observation")
    for item in rows:
        require(decision(item["site"], item["engine"], item["observation"]) == item["outcome"],
                "Decision differs from observation")
    return dict(matched=sum(item["outcome"] == "scripted" for item in rows),
                total=len(plan), public_corpus_credit=0)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--out", type=Path)
    cli.add_argument("--sources", type=Path)
    cli.add_argument("--host")
    for name in pilot.PINS:
        cli.add_argument("--" + name, type=Path)
    args = cli.parse_args()
    if args.out:
        if not args.sources or not args.host or not all(getattr(args, name) for name in pilot.PINS):
            cli.error("Supply the sources, host description and all three pinned workers")
        collect(args.sources, args.out, {name: getattr(args, name).resolve(strict=True) for name in pilot.PINS},
                args.host)
    print(json.dumps(replay(args.check or args.out)))
