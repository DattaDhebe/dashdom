"""Check single-call extraction against compact MCP reads on one local build."""

import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure_replies import (BLOCKS, Client, FROZEN_SHA256, GROUPS, SEEDS, Site,
                             TIMEOUT_MS, cases, compact, discover, require, sha, workload_digest)


@contextmanager
def worker(binary):
    client = Client("dashdom", binary, sys.stderr)
    try:
        require("dashdom_workflow" in discover(client)["tools"], "Build the updated MCP server first")
        yield client
    finally:
        require(client.close(), "Worker did not exit cleanly")


def check(binary):
    require(workload_digest() == FROZEN_SHA256, "Workload changed")
    modes = {"baseline": "compact", "candidate": "workflow"}
    totals = {name: Counter() for name in modes.values()}
    for seed in SEEDS:
        with Site() as site, ExitStack() as stack:
            clients = {s: stack.enter_context(worker(binary)) for s in modes}
            seen = 0
            for block, side, task in cases(seed):
                if task.group != "extraction":
                    continue
                url = site.install(task)
                start = len(site.requests)
                client = clients[side]
                client.calls, client.bytes = [], 0
                client.deadline = perf_counter_ns() + TIMEOUT_MS * 1_000_000

                def call(tool, **args):
                    data = client.call(tool, **args)
                    require(data["url"] == url, "Unexpected extraction URL")
                    return data

                if side == "baseline":
                    answer = compact(call, task, url)
                else:
                    answer = call("dashdom_workflow", url=url, selector=task.selector, limit=100)["texts"]
                requests = site.requests[start:]
                seen += len(requests)
                require(perf_counter_ns() <= client.deadline and task.correct(answer, requests),
                        f"Incorrect result, request sequence or timeout for {side} {task.name}")
                if block:  # Exclude the full first block in each seed.
                    totals[modes[side]].update(tasks=1, calls=len(client.calls), reply_bytes=client.bytes)
        require(seen == len(site.requests), "Unattributed fixture request")
    count = len(SEEDS) * BLOCKS * len(GROUPS["extraction"])
    for mode, calls in (("compact", 2), ("workflow", 1)):
        require(totals[mode]["tasks"] == count and totals[mode]["calls"] == count * calls,
                f"Unexpected sample or tool count for {mode}")
    return dict(binary_sha256=sha(binary), workload_sha256=FROZEN_SHA256, **totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    print(json.dumps(check(parser.parse_args().binary.resolve(strict=True)), indent=2))
