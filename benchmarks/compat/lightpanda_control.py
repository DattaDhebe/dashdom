"""Exercise the pilot's Lightpanda read and rejection rules on fixed offline pages."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import platform
import socket
import sys
import tempfile
from threading import Lock, Thread
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import protocol_smoke as smoke
from protocol_smoke import digest, require

SET = 'document.querySelector(".departure").textContent="G24";'
# Keep the oracle outside both the page and the observation program.
CASES = {
    "inline": ("Loading", SET, "scripted"),
    "delayed": ("Loading", "setTimeout(()=>{" + SET + "},120)", "scripted"),
    "external": ("Loading", None, "scripted"),
    "initial": ("G24", "", "initial"),
    "missing": ("Loading", "", "miss"),
    "throws": ("Loading", SET + 'throw Error("fixture");', "script_error"),
    "rejection": ("Loading", SET + 'Promise.reject("fixture");', "script_error"),
    "denied": ("Loading", SET + 'fetch("/denied").catch(()=>{});', "request_error"),
}
SELECT = 'root=>Array.from(root.querySelectorAll("body output.departure"),node=>node.textContent)'
# A timer starts on installation and restarts for every mutation. The server
# independently counts requests and checks the age of its last response.
READ = """return await new Promise(resolve=>{
    let timer, changes=0;
    const observer=new MutationObserver(()=>{changes++;reset()});
    function reset(){
        clearTimeout(timer);
        timer=setTimeout(()=>{
            observer.disconnect();
            resolve({texts:(""" + SELECT + """)(document),changes,url:location.href});
        },310);
    }
    observer.observe(document,{childList:true,subtree:true,attributes:true,characterData:true});
    reset();
})"""


def source(name):
    text, script, _ = CASES[name]
    tag = '<script src="/task.js"></script>' if script is None else '<script>' + script + '</script>'
    return ('<!doctype html><meta charset=utf-8><body><output class="departure">' +
            text + '</output>' + tag).encode()


@contextmanager
def fixture(body, *, resource=None):
    log = []
    dispatch = Lock()

    class Local(BaseHTTPRequestHandler):
        timeout = 3

        def do_GET(self):
            # Admit a request before waiting for the broker. Even an aborted
            # delivery must invalidate the read. Serialize resource dispatch.
            with dispatch:
                log.append((time.monotonic_ns(), "denied", digest(b"")))
                try:
                    self.deliver()
                except OSError:
                    pass
                finally:
                    _, kind, sha = log[-1]
                    log[-1] = time.monotonic_ns(), kind, sha

        def deliver(self):
            payload, mime, code = {
                "/control": (b"<!doctype html><body></body>", "text/html", 200),
                "/page": (body, "text/html", 200),
                "/task.js": (SET.encode(), "text/javascript", 200),
            }.get(self.path, (b"", "text/plain", 403))
            if resource and self.path not in ("/control", "/page"):
                payload, mime, code = resource(self.path)
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            kind = self.path if code == 200 and self.path in ("/control", "/page", "/task.js") else "denied"
            log[-1] = time.monotonic_ns(), kind, digest(payload)

        def log_message(self, *_):
            pass

    with smoke.LoopbackServer(Local) as server:
        # server_close must join active handlers before a quiet window can
        # be established. A response completed after the answer yields zero.
        server.daemon_threads = False
        thread = Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", log
        finally:
            server.shutdown()
            thread.join(timeout=2)


def tool(worker, name, **arguments):
    worker.calls.append(name)
    result = worker.request("tools/call", name=name, arguments=arguments)
    block, = result["content"]
    require(block["type"] == "text", "Missing MCP text")
    return block["text"]


def observe(path, name):
    body = source(name)
    row = dict(name=name, input_sha256=digest(body), complete=False)
    with tempfile.TemporaryFile() as errors, fixture(body) as (base, log):
        worker = smoke.Worker("lightpanda", path, errors)
        try:
            info = worker.handshake()
            require(info["server"] == dict(name="lightpanda", version=smoke.LIGHTPANDA),
                    "Unexpected server")
            worker.bytes = 0
            worker.deadline = time.perf_counter_ns() + 10_000_000_000
            # Parse the exact bytes before running any task code on a separate
            # empty page. No second fetch of the task or script is needed.
            for step in ("control", "page"):
                status = tool(worker, "goto", url=base + "/" + step, waitUntil="load", timeout=4000)
                require(status == "Navigated. HTTP 200 OK.", "Navigation incomplete")
                if step == "control":
                    script = ("return (" + SELECT + ")(new DOMParser().parseFromString(" +
                              json.dumps(body.decode()) + ",'text/html'));")
                    row["before"] = json.loads(tool(worker, "evaluate", script=script, timeout=2000))
            start = time.monotonic_ns()
            result = json.loads(tool(worker, "evaluate", script=READ, timeout=2000))
            end = time.monotonic_ns()
            require(result["url"] == base + "/page", "Unexpected destination")
            row.update(after=result["texts"], mutations=result["changes"], window_ns=end-start,
                       console_empty=tool(worker, "consoleLogs") == "No console messages.", complete=True)
        except (LookupError, OSError, RuntimeError, TypeError, ValueError) as error:
            row["failure"] = type(error).__name__
        finally:
            row.update(clean=worker.close(), calls=worker.calls, reply_bytes=worker.bytes)
        errors.seek(0)
        # Never store worker logs or page error messages. A console read alone
        # does not cover uncaught exceptions and unhandled promise rejections.
        lines = errors.read(65537)
        row.update(page_error=b"$scope=page_error " in lines, log_truncated=len(lines) > 65536,
                   requests=[[kind, sha] for _, kind, sha in log])
        if row["complete"] and log:
            row["network_quiet_ns"] = end - log[-1][0]
    return row


def classify(row):
    name = row["name"]
    if row["complete"] is not True or row["clean"] is not True or row["log_truncated"] is not False:
        return "incomplete"
    require(type(row["page_error"]) is bool and type(row["console_empty"]) is bool
            and all(smoke.integer(row[k]) for k in ("window_ns", "network_quiet_ns", "mutations")),
            "Invalid control counters")
    expected = [["/control", digest(b"<!doctype html><body></body>")], ["/page", digest(source(name))]]
    if name == "external":
        expected.append(["/task.js", digest(SET.encode())])
    if name == "denied" and row["requests"] == expected + [["denied", digest(b"")]]:
        return "request_error"
    if row["requests"] != expected:
        return "unmatched_input"
    if row["page_error"] or not row["console_empty"]:
        return "script_error"
    if min(row["window_ns"], row["network_quiet_ns"]) < 300_000_000:
        return "unsettled"
    if name == "delayed" and not row["mutations"]:
        return "unobserved_mutation"
    if row["before"] == ["G24"]:
        return "initial"
    return "scripted" if row["before"] == ["Loading"] and row["after"] == ["G24"] else "miss"


def check(path):
    rows = [json.loads(line, object_pairs_hook=smoke.unique_fields) for line in path.read_bytes().splitlines()]
    header = rows.pop(0)
    require(header["engine"] == dict(version=smoke.LIGHTPANDA, sha256=smoke.LP_SHA256,
                                      protocol="MCP " + smoke.PROTOCOL)
            and header["kind"] == "offline-control" and header["interfaces"] == ["lo"]
            and header["os"].startswith("Linux-") and "x86_64" in header["os"]
            and header["selector_sha256"] == digest(SELECT.encode()) and header["read_sha256"] == digest(READ.encode())
            and [row["name"] for row in rows] == list(CASES), "Incomplete or mismatched control run")
    states = {}
    for row in rows:
        name = row["name"]
        require(row["input_sha256"] == digest(source(name)), "Wrong fixture")
        states[name] = classify(row)
        if states[name] == CASES[name][2]:
            require(row["calls"] == ["goto", "evaluate", "goto", "evaluate", "consoleLogs"]
                    and smoke.integer(row["reply_bytes"], 1) and row["before"] == [CASES[name][0]]
                    and row["after"] == (["Loading"] if name == "missing" else ["G24"]),
                    "Incomplete comparison")
            if name in ("throws", "rejection"):
                require(row["page_error"] is True, "Missing worker error evidence")
    return dict(outcomes=states, matched=sum(states[k] == v[2] for k, v in CASES.items()),
                total=len(CASES), public_corpus_credit=0)


def collect(binary, out):
    require(sys.platform == "linux" and platform.machine() == "x86_64" and os.geteuid() != 0
            and [i[1] for i in socket.if_nameindex()] == ["lo"], "Use the offline Linux x64 guest")
    engine = smoke.identify("lightpanda", binary, None)
    with out.open("x", encoding="ascii", newline="\n") as stream:
        print(json.dumps(dict(kind="offline-control", started=datetime.now(timezone.utc).isoformat(),
                              engine=engine, interfaces=["lo"], os=platform.platform(),
                              selector_sha256=digest(SELECT.encode()), read_sha256=digest(READ.encode()))),
              file=stream, flush=True)
        for name in CASES:
            print(json.dumps(observe(binary, name)), file=stream, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--out", type=Path)
    parser.add_argument("--lightpanda", type=Path)
    args = parser.parse_args()
    if args.out:
        if not args.lightpanda:
            parser.error("Provide the pinned --lightpanda binary")
        collect(args.lightpanda.resolve(strict=True), args.out)
    report = check(args.out or args.check)
    print(json.dumps(report, indent=2))
    sys.exit(int(report["matched"] != report["total"]))
