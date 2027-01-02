"""Timing of an exact scripted read on Linux x64 loopback. No live-site credit."""

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler
import json
import math
import os
from pathlib import Path
import platform
import re
import select
import statistics
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from fixture_http import LoopbackServer
from mcp_client import LP_SHA256, LIGHTPANDA, PROTOCOL, Worker

DASHDOM = "d288ebb123374815073d494e9d25d8dc87d7cdc2bc98bc7003c9c3a4fc07a1f8"
ENGINES = ("dashdom", "lightpanda", "chromium")
LIMIT = 10
INTERVAL = .005


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def document(index):
    # The original #result contains only "Loading". The script contains
    # all three labels, so only the selected element is scored.
    return (f'<!doctype html><meta charset="utf-8"><output id="result">Loading</output>'
            f'<script>const rows=["Harbor","Museum","Park"];'
            f'document.getElementById("result").textContent=rows[{index} % 3]</script>').encode()


def answer(index):
    return ["Harbor", "Museum", "Park"][index % 3]


@contextmanager
def fixture():
    seen = []

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/favicon.ico":
                self.send_error(404)
                return
            seen.append(self.path)
            if self.path.startswith("/trip/") and self.path[6:].isdigit():
                body = document(int(self.path[6:]))
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

        def log_message(self, *_):
            pass

    with LoopbackServer(Page) as server:
        thread = Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", seen
        finally:
            server.shutdown()
            thread.join(timeout=2)


def rss(pid):
    # Include renderer and utility descendants, even if they fork from
    # a helper thread. Shared pages count once per mapping in each process.
    pending, seen, total = [pid], set(), 0
    while pending:
        child = pending.pop()
        if child in seen:
            continue
        seen.add(child)
        root = Path(f"/proc/{child}")
        try:
            for field in (root / "status").read_text().splitlines():
                if field.startswith("VmRSS:"):
                    total += int(field.split()[1]) * 1024
            for children in (root / "task").glob("*/children"):
                pending.extend(map(int, children.read_text().split()))
        except OSError:
            continue
    return total


class Memory:
    def __init__(self, pid):
        self.pid, self.stop = pid, Event()
        self.peak = self.count = 0
        self.thread = Thread(target=self.record, daemon=True)
        self.thread.start()

    def record(self):
        while True:
            self.peak = max(self.peak, rss(self.pid))
            self.count += 1
            if self.stop.wait(INTERVAL):
                break

    def finish(self):
        self.stop.set()
        self.thread.join()
        return self.peak, self.count


class Chrome:
    """CDP over inherited pipes. Count all received NUL-delimited records."""
    def __init__(self, path, folder):
        self.serial, self.bytes, self.buffer = 0, 0, b""
        self.calls = []
        # Chrome uses fd 3/4. Isolate descriptor changes in the child.
        setup = ("import os,sys;os.dup2(0,3);os.dup2(1,4);"
                 "os.dup2(2,1);os.execv(sys.argv[1],sys.argv[1:])")
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-c", setup, str(path), "--headless", "--disable-gpu",
             "--no-first-run", "--disable-background-networking", "--disable-sync",
             "--remote-debugging-pipe", f"--user-data-dir={folder}", "about:blank"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def receive(self):
        while b"\0" not in self.buffer:
            remaining = (self.deadline - time.perf_counter_ns()) / 1e9
            if remaining <= 0 or not select.select([self.proc.stdout], [], [], remaining)[0]:
                raise TimeoutError
            part = os.read(self.proc.stdout.fileno(), 65536)
            if not part or len(self.buffer) > 4 * 1024 * 1024:
                raise RuntimeError("CDP stopped or reply too large")
            self.buffer += part
        line, self.buffer = self.buffer.split(b"\0", 1)
        self.bytes += len(line) + 1
        return json.loads(line)

    def send(self, method, **params):
        self.serial += 1
        self.calls.append(method)
        msg = dict(id=self.serial, method=method, params=params)
        if method.startswith(("Page.", "Runtime.")):
            msg["sessionId"] = self.session
        self.proc.stdin.write(json.dumps(msg).encode() + b"\0")
        self.proc.stdin.flush()
        while True:
            item = self.receive()
            if item.get("id") == self.serial:
                return item["result"]

    def handshake(self):
        self.send("Browser.getVersion")
        target = self.send("Target.createTarget", url="about:blank")
        self.session = self.send("Target.attachToTarget", targetId=target["targetId"],
                                 flatten=True)["sessionId"]
        self.send("Page.enable")

    def visit(self, url):
        self.send("Page.navigate", url=url)
        while True:
            msg = self.receive()
            if msg.get("sessionId") == self.session and msg.get("method") == "Page.loadEventFired":
                break
        expr = "({url:location.href,texts:Array.from(document.querySelectorAll('#result'),e=>e.textContent)})"
        value = self.send("Runtime.evaluate", expression=expr, returnByValue=True)["result"]["value"]
        require(value["url"] == url, "Unexpected destination")
        return value["texts"]

    def close(self):
        self.deadline = time.perf_counter_ns() + 5_000_000_000
        try:
            self.send("Browser.close")
            return self.proc.wait(timeout=5) == 0
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            return False
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdin.close()
            self.proc.stdout.close()


def visit(worker, name, url):
    if name == "chromium":
        return worker.visit(url)
    if name == "lightpanda":
        script = "return {texts:Array.from(document.querySelectorAll('#result'),e=>e.textContent)};"
        return worker.call("evaluate", url=url, script=script, timeout=LIMIT * 1000)["texts"]
    worker.call("dashdom_navigate", url=url, view="text")
    result = worker.call("dashdom_extract", selector="#result", limit=2)
    return [item["text"] for item in result["elements"]]


def one(name, path, base, seen, start, block, warm, save):
    with tempfile.TemporaryDirectory() as folder:
        worker = memory = None
        try:
            t0 = time.perf_counter_ns()
            worker = (Chrome(path, folder) if name == "chromium"
                      else Worker(name, path, subprocess.DEVNULL))
            memory = Memory(worker.proc.pid)
            worker.deadline = t0 + LIMIT * 10**9
            worker.handshake()
            startup = time.perf_counter_ns() - t0
            hello = worker.bytes
            for n in range(warm + 1):
                idx = block * (warm + 1) + n
                route = f"/trip/{idx}"
                worker.bytes, worker.calls = 0, []
                before = len(seen)
                begin = time.perf_counter_ns()
                worker.deadline = (begin if n else t0) + LIMIT * 10**9
                result = visit(worker, name, base + route)
                end = time.perf_counter_ns()
                state = ("timeout" if end > worker.deadline else
                         "correct" if result == [answer(idx)] and seen[before:] == [route] else "miss")
                save(dict(kind="read", engine=name, index=idx, status=state,
                          input_sha256=digest(document(idx)), answer_sha256=digest(json.dumps(result).encode()),
                          requests=len(seen) - before, task_ns=end - begin,
                          wall_ns=end - (begin if n else t0), response_bytes=worker.bytes,
                          commands=len(worker.calls), mcp_calls=None if name == "chromium" else len(worker.calls)))
                start += 1
        except Exception as error:
            status = "timeout" if isinstance(error, TimeoutError) else "failed"
            for n in range(start, warm + 1):
                save(dict(kind="read", engine=name, index=block * (warm + 1) + n,
                          status=status if n == start else "unavailable"))
        finally:
            peak, count = memory.finish() if memory else (0, 0)
            closed = False
            if worker:
                try:
                    closed = worker.close()
                except Exception:
                    if worker.proc.poll() is None:
                        worker.proc.kill()
                        worker.proc.wait()
            save(dict(kind="end", engine=name, block=block, clean=closed, peak_tree_rss_bytes=peak,
                      memory_samples=count, startup_ns=locals().get("startup"), hello_bytes=locals().get("hello")))

def identify(engine, path, chromium_hash):
    path = path.resolve(strict=True)
    with path.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    require(actual == dict(dashdom=DASHDOM, lightpanda=LP_SHA256, chromium=chromium_hash)[engine],
            "Unexpected binary hash")
    version = subprocess.check_output([str(path), "version" if engine == "lightpanda" else "--version"],
                                      text=True, timeout=10, stderr=subprocess.DEVNULL).strip()
    require(version and (engine == "chromium" or
                         ("2.1.1" if engine == "dashdom" else LIGHTPANDA) in version), "Version mismatch")
    return dict(version=version, sha256=actual, protocol="CDP pipe" if engine == "chromium" else "MCP " + PROTOCOL)


def order(engines, block):
    i = block % len(engines)
    return engines[i:] + engines[:i]


def run(args):
    require(sys.platform == "linux" and platform.machine() == "x86_64" and os.geteuid() != 0,
            "Run the workers unprivileged on Linux x64")
    require(1 <= args.blocks <= 60 and 1 <= args.warm <= 40, "Invalid schedule")
    paths = {name: getattr(args, name).resolve() for name in ENGINES if getattr(args, name)}
    require(paths and "dashdom" in paths, "A pinned DashDOM build is required")
    engines = {name: identify(name, path, args.chromium_sha256) for name, path in paths.items()}
    cpu = next((line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")), platform.processor())
    meta = dict(kind="schedule", schema="loopback-v1", engines=engines, os=platform.platform(),
                cpu=cpu, logical_cpus=os.cpu_count(), host=args.host, runtime=platform.python_version(),
                started=datetime.now(timezone.utc).isoformat(), concurrency=1, sample_ms=5,
                deadline_s=LIMIT, blocks=args.blocks, warm=args.warm)
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / "raw.jsonl").open("x", encoding="ascii") as raw, fixture() as (base, seen):
        def save(row):
            print(json.dumps(row, separators=(",", ":")), file=raw, flush=True)

        save(meta)
        for block in range(args.blocks):
            for name in order(list(engines), block):
                save(dict(kind="start", block=block, engine=name))
                one(name, paths[name], base, seen, 0, block, args.warm, save)
        save(dict(kind="done"))
    return render(args.out, write=True)


def integer(value, minimum=0):
    # JSON booleans compare equal to integer zero and one in Python.
    return type(value) is int and value >= minimum


def validate_schedule(meta):
    require(meta.get("schema") == "loopback-v1" and all(integer(meta.get(k), 1) for k in
            ("concurrency", "sample_ms", "deadline_s", "blocks", "warm", "logical_cpus"))
            and meta["concurrency"] == 1 and meta["sample_ms"] == 5 and meta["deadline_s"] == LIMIT
            and meta["blocks"] <= 60 and meta["warm"] <= 40, "Schedule mismatch")
    require(all(isinstance(meta.get(k), str) and meta[k].strip() for k in
                ("host", "cpu", "os", "runtime", "started")) and meta["os"].startswith("Linux-")
            and "x86_64" in meta["os"] and datetime.fromisoformat(meta["started"]).tzinfo is not None,
            "Missing Linux x64 environment or timestamp")
    engines = meta.get("engines")
    require(isinstance(engines, dict) and "dashdom" in engines and
            list(engines) == [e for e in ENGINES if e in engines], "Unexpected engines or launch order")
    for engine, pin in engines.items():
        protocol = "CDP pipe" if engine == "chromium" else "MCP " + PROTOCOL
        require(isinstance(pin, dict) and pin.get("protocol") == protocol
                and isinstance(pin.get("sha256"), str) and re.fullmatch("[0-9a-f]{64}", pin["sha256"])
                and isinstance(pin.get("version"), str) and pin["version"].strip(),
                f"Invalid {engine} identity")
        if engine != "chromium":
            expected = ("dashdom 2.1.1", DASHDOM) if engine == "dashdom" else (LIGHTPANDA, LP_SHA256)
            require((pin["version"], pin["sha256"]) == expected, f"Unexpected {engine} version or hash")


def validate_read(row, engine, idx, cold, stopped):
    """A thrown error stops this launch. A measured miss or late reply does not."""
    require(row.get("engine") == engine and integer(row.get("index")) and row["index"] == idx,
            "Missing or reordered read")
    status = row.get("status")
    if set(row) == {"kind", "engine", "index", "status"}:
        require(status == "unavailable" if stopped else status in ("failed", "timeout"),
                "Invalid unmeasured read or failure sequence")
        return True
    require(not stopped and status in ("correct", "miss", "timeout"), "Unexpected measured read")
    commands = 1 if engine == "lightpanda" else 2
    require(integer(row.get("commands")) and row["commands"] == commands and "mcp_calls" in row
            and (row["mcp_calls"] is None if engine == "chromium" else
                 integer(row["mcp_calls"]) and row["mcp_calls"] == commands), "Command count mismatch")
    require(integer(row.get("requests")) and integer(row.get("response_bytes"), 1)
            and integer(row.get("task_ns"), 1) and integer(row.get("wall_ns"), 1)
            and row["task_ns"] <= row["wall_ns"] and (cold or row["task_ns"] == row["wall_ns"])
            and (row["wall_ns"] > LIMIT * 10**9) == (status == "timeout"), "Incorrect timing or byte count")
    require(row.get("input_sha256") == digest(document(idx))
            and isinstance(row.get("answer_sha256"), str) and re.fullmatch("[0-9a-f]{64}", row["answer_sha256"]),
            "Invalid fixture or answer digest")
    if status == "correct":
        require(row["requests"] == 1 and row["answer_sha256"] == digest(json.dumps([answer(idx)]).encode()),
                "Incorrect answer or request count")
    return False


def timing(group, engine):
    """Summarize an already validated, fully correct set of equivalent reads."""
    ms = sorted(row["wall_ns"] / 1e6 for row in group)
    return dict(n=len(ms), median_ms=statistics.median(ms), p95_ms=ms[math.ceil(.95 * len(ms)) - 1],
                tasks_per_active_s=1000 * len(ms) / sum(ms),
                mcp_calls=None if engine == "chromium" else sum(row["mcp_calls"] for row in group),
                response_bytes=sum(row["response_bytes"] for row in group))


def summarize(records):
    rows = iter(records)

    def take(kind):
        row = next(rows, None)
        require(isinstance(row, dict) and row.get("kind") == kind, f"Missing or reordered {kind} record")
        return row

    meta = take("schedule")
    validate_schedule(meta)
    engines, warm = meta["engines"], meta["warm"]
    reads, ends = {e: [] for e in engines}, {e: [] for e in engines}
    for b in range(meta["blocks"]):
        for e in order(list(engines), b):
            launch = take("start")
            require(integer(launch.get("block")) and launch == dict(kind="start", block=b, engine=e),
                    "Missing launch")
            stopped = False
            for n in range(warm + 1):
                row = take("read")
                idx = b * (warm + 1) + n
                stopped = validate_read(row, e, idx, n == 0, stopped)
                reads[e].append(row)
            end = take("end")
            require(integer(end.get("block")) and end["block"] == b and end.get("engine") == e
                    and type(end.get("clean")) is bool, "Missing shutdown")
            require(integer(end.get("peak_tree_rss_bytes")) and integer(end.get("memory_samples"))
                    and all(k in end and (end[k] is None or integer(end[k])) for k in ("startup_ns", "hello_bytes")),
                    "Invalid process or startup metrics")
            cold = reads[e][-warm - 1]
            if "wall_ns" in cold:
                require(integer(end["startup_ns"], 1) and integer(end["hello_bytes"], 1)
                        and cold["wall_ns"] >= end["startup_ns"] + cold["task_ns"],
                        "Cold time must include startup and the first task")
            ends[e].append(end)
    sentinel = object()
    require(take("done") == {"kind": "done"} and next(rows, sentinel) is sentinel, "Trailing evidence")
    report = {}
    for e, items in reads.items():
        totals = Counter(row["status"] for row in items)
        clean = all(row["clean"] and row["peak_tree_rss_bytes"] > 0 and row["memory_samples"] > 0
                    and row["startup_ns"] and row["hello_bytes"] for row in ends[e])
        rec = report[e] = dict(total=len(items), counts=dict(totals), clean_and_sampled=clean)
        if not clean or totals["correct"] != len(items):
            continue
        rec["peak_tree_rss_bytes"] = max(row["peak_tree_rss_bytes"] for row in ends[e])
        rec["hello_bytes"] = sum(row["hello_bytes"] for row in ends[e])
        for kind in ("cold", "warm"):
            group = [row for row in items if (row["index"] % (warm + 1) == 0) == (kind == "cold")]
            rec[kind] = timing(group, e)
    return dict(schedule=meta, results=report)


def unique_fields(fields):
    row = dict(fields)
    require(len(row) == len(fields), "Duplicate field in raw evidence")
    return row


def render(path, write=False):
    with (path / "raw.jsonl").open(encoding="ascii") as source:
        data = summarize(json.loads(line, object_pairs_hook=unique_fields) for line in source)
    table = ["| Engine | Correct | Mode | n | Median ms | p95 ms | Reads/s | MCP calls | Reply bytes | Peak tree MiB |",
             "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    bars = ["<svg xmlns='http://www.w3.org/2000/svg' width='660' height='250' role='img' aria-label='Correct local reads by engine'>",
            "<rect width='100%' height='100%' fill='#f8fafc'/><g fill='#142f42' font-family='sans-serif' font-size='17'>",
            "<text x='24' y='32' font-weight='bold'>Scripted station reads · Linux x64 loopback</text>"]
    for i, e in enumerate(ENGINES):
        trial = data["results"].get(e)
        score = f"{trial['counts'].get('correct', 0)}/{trial['total']}" if trial else "Unavailable"
        y = 80 + i * 62
        bars.append(f"<text x='24' y='{y}'>{e}</text><text x='520' y='{y}'>{score}</text>")
        if trial:
            width = 350 * trial["counts"].get("correct", 0) / trial["total"]
            bars.append(f"<rect x='150' y='{y-16}' width='{width}' height='17' fill='#076b69'/>")
        if not trial or "warm" not in trial:
            table.append(f"| {e} | {score} | — | — | — | — | — | — | — | — |")
            continue
        for mode in ("cold", "warm"):
            row = trial[mode]
            table.append(f"| {e} | {score} | {mode} | {row['n']} | {row['median_ms']:.2f} | {row['p95_ms']:.2f} | "
                         f"{row['tasks_per_active_s']:.1f} | {row['mcp_calls'] or '—'} | {row['response_bytes']} | "
                         f"{trial['peak_tree_rss_bytes']/2**20:.2f} |")
    for filename, content in [("report.json", json.dumps(data, indent=2)), ("table.md", "\n".join(table)),
                              ("correct.svg", "\n".join([*bars, "</g></svg>"]))]:
        dest = path / filename
        if write:
            with dest.open("x", encoding="utf8", newline="\n") as stream:
                stream.write(content + "\n")
        else:
            require(dest.read_text(encoding="utf8") == content + "\n", "Report differs from raw " + filename)
    print("\n".join(table))
    return all("warm" in trial for trial in data["results"].values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--check", type=Path)
    for name in ENGINES:
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--chromium-sha256")
    parser.add_argument("--blocks", type=int, default=6)
    parser.add_argument("--warm", type=int, default=4)
    parser.add_argument("--host", default="unspecified")
    options = parser.parse_args()
    sys.exit(0 if (render(options.check) if options.check else run(options)) else 1)
