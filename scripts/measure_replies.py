"""Measure complete MCP task replies, including all follow-up calls.

    python -B scripts/measure_replies.py --baseline v1/dashdom.exe --candidate target/release/dashdom.exe --out target/replies
    python -B scripts/measure_replies.py --replay target/replies
    python -B scripts/test_measure_replies.py

The default baseline is the verified Windows GNU binary matching 88cc799.
For a separate reproduction use --baseline-sha256 with the digest of an
independently built baseline. Replay reads the saved files offline without
running either browser. Preserve manifest.json with the entire output folder.
"""

import argparse
from contextlib import ExitStack, contextmanager
import gzip
import hashlib
import json
from pathlib import Path
import platform
from queue import Queue
import re
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from mcp_client import PROTOCOL, TIMEOUT_MS, Worker, dashdom
from run import command, sha
from workload import BLOCKS, ENGINES, FROZEN_SHA256, GROUPS, SEEDS, Site, schedule, workload_digest

V1 = "47e01886729ce3b58f4f277793824f93b8b42e75f49b978c5b6feefb36d5693c"
SIDES = ("baseline", "candidate")
# Only the schedule slots are reused. Both workers run DashDOM.
SLOTS = dict(zip(ENGINES, SIDES))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compact(call, task, url):
    view = {"documents": "text", "dynamic": "text", "extraction": "summary",
            "navigation": "refs", "forms": "refs"}[task.group]
    page = call("dashdom_navigate", url=url, view=view)
    if task.group == "documents":
        return [page["title"], page["text"]]
    if task.group == "extraction":
        return call("dashdom_extract", selector=task.selector, limit=100, text_only=True)["texts"]

    def ref(tag, label=None):
        match, = [el["reference"] for el in page["elements"]
                  if el["tag"] == tag and (label is None or el["text"] == label)]
        return match

    if task.group == "navigation":
        for i in range(task.clicks):
            page = call("dashdom_click", element_ref=ref("a", "Continue"),
                        view="text" if i + 1 == task.clicks else "refs")
        return page["text"]
    if task.fields:
        # Controls on these fixtures stay attached throughout the form.
        for tag, value in task.fields:
            call("dashdom_fill", element_ref=ref(tag), value=value, view="summary")
        call("dashdom_click", element_ref=ref("button"), view="summary")
    match = re.search("⟦[^⟧]+⟧", page.get("text", ""))
    if not match:
        page = call("dashdom_wait", selector="#ready", timeout_ms=TIMEOUT_MS, view="text")
        match = re.search("⟦[^⟧]+⟧", page["text"])
    return match[0] if match else None


class Client(Worker):
    def request(self, method, **params):
        result = super().request(method, **params)
        if method == "tools/call":
            text, = result["content"]
            require(text["type"] == "text" and json.loads(text["text"]) == result["structuredContent"],
                    "inconsistent text and structured responses")
        return result


class Recorder(Client):
    """Save the original stdout lines before the v1 client decodes them."""

    def __init__(self, path, stderr, wire):
        self.wire = wire
        super().__init__("dashdom", path, stderr)

    def read(self):
        for line in self.proc.stdout:
            self.wire.write(line)
            self.replies.put(line)
        self.replies.put(None)


class Playback(Client):
    """Feed the same JSON-RPC decoder the saved frames with no subprocess."""

    def __init__(self, path):
        self.engine = "dashdom"
        self.command = []
        self.serial = self.bytes = self.started = self.deadline = 0
        self.replies = Queue()
        with gzip.open(path, "rb") as wire:
            for line in wire:
                require(line.endswith(b"\n"), "truncated MCP frame")
                self.replies.put(line)
        self.replies.put(None)

    def send(self, *args, **kwargs):
        pass


def discover(client):
    hello = client.handshake()
    return {key: hello[key] for key in ("protocol", "server", "tools", "cold_ns")}


def observe(client, side, task, url):
    client.bytes, client.calls = 0, []
    calls = []

    def call(tool, **args):
        before = client.bytes
        entry = {"name": tool, "arguments": args}
        calls.append(entry)
        try:
            result = client.call(tool, **args)
        finally:
            entry["bytes"] = client.bytes - before
        require(result["url"].startswith(url), "unexpected source URL")
        return result

    answer = error = None
    try:
        answer = (dashdom if side == "baseline" else compact)(call, task, url)
    except (RuntimeError, LookupError, ValueError, OSError, TypeError, StopIteration) as exc:
        error = f"{type(exc).__name__} {exc}"
    return dict(calls=calls, response_bytes=client.bytes, answer=answer, error=error)


def cases(seed):
    for block, order, batch in schedule(seed):
        for slot in order:
            for task in batch:
                yield block, SLOTS[slot], task


@contextmanager
def worker(out, trial, side, path, log):
    name = f"{trial}-{side}"
    with (out / f"{name}.stderr").open("xb") as err, gzip.open(out / f"{name}.jsonl.gz", "xb") as wire:
        client = Recorder(path, err, wire)
        try:
            hello = discover(client)
            log("start", trial=trial, side=side, response_bytes=client.bytes, **hello)
            yield client
        finally:
            clean = client.close()
            log("stop", trial=trial, side=side, clean=clean)
            require(clean, f"{name} failed to shut down cleanly")


def run(out, paths, meta):
    with (out / "raw.jsonl").open("x", encoding="utf-8", newline="\n") as raw:
        def log(kind, **fields):
            print(json.dumps(dict(kind=kind, **fields), separators=(",", ":")), file=raw, flush=True)

        log("meta", **meta)
        try:
            for trial, seed in enumerate(SEEDS, 1):
                with Site() as site, ExitStack() as stack:
                    log("trial", trial=trial, base=site.base)
                    clients = {s: stack.enter_context(worker(out, trial, s, paths[s], log)) for s in SIDES}
                    count = 0
                    for block, side, task in cases(seed):
                        url = site.install(task)
                        first = len(site.requests)
                        client = clients[side]
                        start = perf_counter_ns()
                        client.deadline = start + TIMEOUT_MS * 1_000_000
                        row = observe(client, side, task, url)
                        timeout = perf_counter_ns() > client.deadline
                        requests = site.requests[first:]
                        count += len(requests)
                        correct = not timeout and row["error"] is None and task.correct(row["answer"], requests)
                        log("sample", trial=trial, block=block, side=side, name=task.name, seed=task.seed,
                            requests=requests, timeout=timeout, correct=correct, **row)
                        require(correct, f"failed {side} {trial}/{block}/{task.name}, see raw.jsonl")
                log("end", trial=trial, requests=len(site.requests))
                require(count == len(site.requests), "unattributed fixture requests")
            log("complete")
        except BaseException as exc:
            log("abort", error=repr(exc))
            raise


def hashes(files):
    # Source identity is independent of the checkout's line endings.
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in sorted(files) if p.is_file()}


def harness():
    return hashes([Path(__file__).resolve(), *(ROOT / "benchmarks").glob("*.py")])


def sources():
    return hashes([ROOT / "Cargo.lock", ROOT / "Cargo.toml", *(ROOT / "src").rglob("*")])


def metadata(paths, expected):
    binaries = {s: {"sha256": sha(p), "name": p.name} for s, p in paths.items()}
    require(binaries["baseline"]["sha256"] == expected, "baseline digest mismatch")
    require(binaries["candidate"]["sha256"] != expected, "candidate must differ from baseline")
    for side, path in paths.items():
        binaries[side]["version"] = command(path, "--version")
        require(binaries[side]["version"], f"missing {side} version")
    return dict(format=1, workload=workload_digest(), seeds=list(SEEDS), blocks=BLOCKS,
                timeout_ms=TIMEOUT_MS, retries=0, protocol=PROTOCOL, cache="no-store",
                baseline="88cc799 Windows GNU" if expected == V1 else "user-supplied SHA-256",
                baseline_sha256=expected, binaries=binaries, candidate_sources=sources(),
                harness=harness(), checkout_head=command("git", "-C", ROOT, "rev-parse", "HEAD"),
                python=platform.python_version(), host=platform.platform(), machine=platform.machine())


def compare(totals):
    baseline, candidate = (totals[s]["response_bytes"] for s in SIDES)
    require(baseline > 0 and candidate > 0, "empty response total")
    return dict(totals=totals, ratio=candidate / baseline, passed=2 * candidate <= baseline)


def analyze(out):
    events = iter(json.loads(line) for line in (out / "raw.jsonl").read_bytes().splitlines())

    def take(kind, **expected):
        event = next(events, None)
        require(event and event.pop("kind") == kind, f"missing or out-of-order {kind}")
        for key, value in expected.items():
            require(event.pop(key) == value, f"unexpected {kind}.{key}")
        return event

    meta = take("meta", format=1, workload=FROZEN_SHA256, seeds=list(SEEDS), blocks=BLOCKS,
                timeout_ms=TIMEOUT_MS, retries=0, protocol=PROTOCOL, cache="no-store", harness=harness())
    require(meta["binaries"]["baseline"]["sha256"] == meta["baseline_sha256"]
            != meta["binaries"]["candidate"]["sha256"], "invalid binary pair")
    trials = []
    for trial, seed in enumerate(SEEDS, 1):
        base = take("trial", trial=trial)["base"]
        clients = {s: Playback(out / f"{trial}-{s}.jsonl.gz") for s in SIDES}
        startup = {}
        for side, client in clients.items():
            hello = discover(client)
            del hello["cold_ns"]
            event = take("start", trial=trial, side=side, response_bytes=client.bytes, **hello)
            require(event["cold_ns"] > 0, "invalid cold start")
            startup[side] = dict(cold_ns=event["cold_ns"], response_bytes=client.bytes)
        totals = {s: dict(tasks=0, calls=0, response_bytes=0,
                          groups={g: dict(tasks=0, calls=0, response_bytes=0) for g in GROUPS}) for s in SIDES}
        count = 0
        for block, side, task in cases(seed):
            result = observe(clients[side], side, task, base + task.prefix)
            row = take("sample", trial=trial, block=block, side=side, name=task.name,
                       seed=task.seed, timeout=False, correct=True, **result)
            require(result["error"] is None and task.correct(result["answer"], row["requests"]),
                    f"incorrect {side} {trial}/{block}/{task.name}")
            count += len(row["requests"])
            if block:  # warm-up correctness is mandatory but its traffic is unscored
                for total in (totals[side], totals[side]["groups"][task.group]):
                    total["tasks"] += 1
                    total["calls"] += len(result["calls"])
                    total["response_bytes"] += result["response_bytes"]
        for side in reversed(SIDES):
            take("stop", trial=trial, side=side, clean=True)
            require(clients[side].replies.qsize() == 1, "unconsumed MCP output")
        take("end", trial=trial, requests=count)
        trials.append(dict(trial=trial, seed=seed, startup=startup, **compare(totals)))
    take("complete")
    require(next(events, None) is None, "trailing events")
    return dict(accepted=all(t["passed"] for t in trials), baseline=meta["baseline"],
                binaries=meta["binaries"], trials=trials, failures=0, timeouts=0, retries=0)


def write(out, name, data):
    with (out / name).open("x", encoding="utf-8", newline="\n") as f:
        print(json.dumps(data, indent=2), file=f)


def manifest(out):
    names = ["raw.jsonl", "report.json"]
    names.extend(f"{n}-{s}.{ext}" for n in range(1, len(SEEDS) + 1)
                 for s in SIDES for ext in ("jsonl.gz", "stderr"))
    return {name: sha(out / name) for name in names}


def replay(out):
    require(manifest(out) == json.loads((out / "manifest.json").read_bytes()), "artifact digest mismatch")
    report = analyze(out)
    require(report == json.loads((out / "report.json").read_bytes()), "report mismatch")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--baseline-sha256", type=str.lower, help="explicit digest for a separate reproduction")
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    require(workload_digest() == FROZEN_SHA256, "v1 workload changed")
    if args.replay:
        if args.baseline or args.candidate or args.out or args.baseline_sha256:
            parser.error("use --replay DIR alone")
        report = replay(args.replay)
    else:
        if not (args.baseline and args.candidate and args.out):
            parser.error("specify --baseline PATH --candidate PATH --out DIR")
        paths = {s: getattr(args, s).resolve(strict=True) for s in SIDES}
        meta = metadata(paths, args.baseline_sha256 or V1)
        args.out.mkdir(parents=True, exist_ok=False)
        run(args.out, paths, meta)
        require(meta["candidate_sources"] == sources() and meta["harness"] == harness()
                and all(sha(p) == meta["binaries"][s]["sha256"] for s, p in paths.items()),
                "sources or binaries changed during measurement")
        write(args.out, "report.json", analyze(args.out))
        write(args.out, "manifest.json", manifest(args.out))
        report = replay(args.out)
    print(json.dumps(report, indent=2))
    return 0 if report["accepted"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, EOFError) as error:
        sys.exit(f"Reply comparison failed. {error}")
