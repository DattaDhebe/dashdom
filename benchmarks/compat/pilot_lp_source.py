"""Replay the exact Selenium source in Lightpanda MCP with only loopback available."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import socket
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lightpanda_control as lp
import protocol_smoke as smoke
from protocol_smoke import digest, require

SOURCE = "97179c187a27e230036f15ee8615213366ebd1ec8cc93ac70ef8afb8737331f3"
TASK = "c1f9c76af372abec4f5d18df0946aa59980b241aa587f7b96449de86724a97a5"
TARGET = "body #withDocumentWrite:not(title)"
EXPECTED = {"before": [""], "after": ["with document.write and with document.write again"]}

# Apply the same text-node filtering as Reference.texts in run.py. The target
# itself contains JavaScript, so reading its textContent would include code.
SELECT = r"""root => Array.from(root.querySelectorAll(%s), el => {
    const walker = root.createTreeWalker(el, 4);
    let result = "";
    for (let node; result.length < 4096 && (node = walker.nextNode());) {
        if (node.parentElement.closest("script,style,template,noscript,[hidden]")) continue;
        const part = node.data.trim().replace(/\s+/gu, " ");
        if (part) result += (result ? " " : "") + part.slice(0, 4096);
    }
    return result.slice(0, 4096);
})""" % json.dumps(TARGET)
READ = lp.READ.replace(lp.SELECT, SELECT)


def observe(binary, body, selector=TARGET):
    select = SELECT.replace(json.dumps(TARGET), json.dumps(selector))
    read = lp.READ.replace(lp.SELECT, select)
    row = dict(complete=False, before=None, after=None)
    with tempfile.TemporaryFile() as errors, lp.fixture(body) as (base, log):
        worker = smoke.Worker("lightpanda", binary, errors)
        try:
            info = worker.handshake()
            require(info["server"] == dict(name="lightpanda", version=smoke.LIGHTPANDA),
                    "Unexpected server")
            worker.bytes = 0
            worker.deadline = time.perf_counter_ns() + 10_000_000_000
            for step in ("control", "page"):
                status = lp.tool(worker, "goto", url=base + "/" + step, waitUntil="load", timeout=4000)
                require(status == "Navigated. HTTP 200 OK.", "Navigation incomplete")
                if step == "control":
                    raw = body.decode("utf8")
                    row["static_sha256"] = digest(raw.encode("utf8"))
                    code = ("return (" + select + ")(new DOMParser().parseFromString(" +
                            json.dumps(raw) + ",'text/html'));")
                    row["before"] = json.loads(lp.tool(worker, "evaluate", script=code, timeout=2000))
            start = time.monotonic_ns()
            result = json.loads(lp.tool(worker, "evaluate", script=read, timeout=2000))
            end = time.monotonic_ns()
            require(result["url"] == base + "/page", "Unexpected destination")
            row.update(after=result["texts"], mutations=result["changes"], window_ns=end - start,
                       console_empty=lp.tool(worker, "consoleLogs") == "No console messages.", complete=True)
        except (LookupError, OSError, RuntimeError, TypeError, ValueError) as error:
            row["failure"] = type(error).__name__
        finally:
            row.update(clean=worker.close(), calls=worker.calls, reply_bytes=worker.bytes)
        errors.seek(0)
        lines = errors.read(65537)
        row.update(page_error=b"$scope=page_error " in lines, log_truncated=len(lines) > 65536,
                   requests=[[kind, sha] for _, kind, sha in log])
        if row["complete"] and log:
            row["network_quiet_ns"] = end - log[-1][0]
    return row


def classify(row, source=SOURCE, expected=EXPECTED):
    if row["complete"] is not True or row["clean"] is not True or row["log_truncated"] is not False:
        return "incomplete"
    if row["static_sha256"] != source or row["requests"] != [
            ["/control", digest(b"<!doctype html><body></body>")], ["/page", source]]:
        return "unmatched_input"
    require(row["calls"] == ["goto", "evaluate", "goto", "evaluate", "consoleLogs"]
            and smoke.integer(row["reply_bytes"], 1)
            and all(smoke.integer(row[k]) for k in ("mutations", "window_ns", "network_quiet_ns"))
            and type(row["console_empty"]) is bool and type(row["page_error"]) is bool,
            "Incomplete MCP evidence")
    if row["page_error"] or not row["console_empty"]:
        return "script_error"
    if min(row["window_ns"], row["network_quiet_ns"]) < 300_000_000:
        return "unsettled"
    if row["before"] != expected["before"]:
        return "wrong_initial_state"
    return "scripted" if row["after"] == expected["after"] else "miss"


def check(path):
    header, row = [json.loads(line, object_pairs_hook=smoke.unique_fields)
                   for line in path.read_bytes().splitlines()]
    require(header["kind"] == "offline-selenium" and header["interfaces"] == ["lo"]
            and datetime.fromisoformat(header["started"]).tzinfo == timezone.utc
            and smoke.integer(header["uid"], 1)
            and header["os"].startswith("Linux-") and "x86_64" in header["os"]
            and header["engine"] == dict(version=smoke.LIGHTPANDA, sha256=smoke.LP_SHA256,
                                         protocol="MCP " + smoke.PROTOCOL)
            and header["task_sha256"] == TASK and header["source_sha256"] == SOURCE
            and header["selector_sha256"] == digest(SELECT.encode())
            and header["read_sha256"] == digest(READ.encode()), "Different source, engine or control")
    outcome = classify(row)
    require(row["outcome"] == outcome, "Recorded decision differs from observation")
    return dict(expected=EXPECTED, observed=dict(before=row["before"], after=row["after"]),
                outcome=outcome, matched=outcome == "scripted", public_corpus_credit=0)


def collect(binary, source, out):
    require(sys.platform == "linux" and platform.machine() == "x86_64" and os.geteuid() != 0
            and [i[1] for i in socket.if_nameindex()] == ["lo"], "Use the offline Linux x64 guest")
    body = source.read_bytes()
    require(digest(body) == SOURCE, "Use the pinned Selenium source")
    engine = smoke.identify("lightpanda", binary, None)
    header = dict(kind="offline-selenium", started=datetime.now(timezone.utc).isoformat(),
                  engine=engine, interfaces=["lo"], uid=os.geteuid(), os=platform.platform(),
                  task_sha256=TASK, source_sha256=SOURCE, selector_sha256=digest(SELECT.encode()),
                  read_sha256=digest(READ.encode()))
    with out.open("x", encoding="ascii", newline="\n") as stream:
        print(json.dumps(header), file=stream, flush=True)
        os.fsync(stream.fileno())
        row = observe(binary, body)
        print(json.dumps(dict(row, outcome=classify(row))), file=stream, flush=True)
        os.fsync(stream.fileno())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--out", type=Path)
    cli.add_argument("--source", type=Path)
    cli.add_argument("--lightpanda", type=Path)
    args = cli.parse_args()
    if args.out:
        if not (args.source and args.lightpanda):
            cli.error("Provide --source and --lightpanda")
        collect(args.lightpanda.resolve(strict=True), args.source, args.out)
    print(json.dumps(check(args.out or args.check), indent=2))
