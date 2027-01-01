"""Repeat the eight-URL DashDOM check using public-network defaults (Python 3.11+)."""
import argparse
import asyncio
import csv
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import sys
from time import monotonic
from unicodedata import normalize
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compat.soak import PROTOCOL, Worker

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "docs/results/mcp-reads"


def plan(bundle_version=None):
    data = json.loads((RESULTS / "cases.json").read_bytes())
    cases = {case["id"]: case for case in data["cases"]}
    with (RESULTS / "observations.csv").open(encoding="utf-8", newline="") as source:
        schedule = [(r["case"], r["mode"], int(r["repetition"])) for r in csv.DictReader(source)]
    required = {(case, mode, n) for case in cases for mode in ("md", "css") for n in range(1, 5)}
    if (data["protocol"] != PROTOCOL or len(cases) != 8 or len(schedule) != 64
            or set(schedule) != required):
        raise ValueError("incomplete MCP comparison plan")
    # Keep the original run frozen. After publishing a bundle, a separately
    # labelled rerun can require its exact versioned download URL.
    if bundle_version is not None:
        if not re.fullmatch(r"\d+\.\d+\.\d+", bundle_version):
            raise ValueError("expected a numeric bundle release")
        name = f"dashdom-{bundle_version}.mcpb"
        cases["agent"]["markdown_phrases"] = [name]
        cases["agent"]["expected_text"] = (
            f"https://github.com/DattaDhebe/dashdom/releases/download/v{bundle_version}/{name}")
    return cases, schedule


def source_digest(name):
    # Git may check the fixtures out with CRLF on Windows.
    return sha256((RESULTS / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def words(text):
    return " ".join(re.findall(r"\w+", normalize("NFKC", text).casefold()))


def matches(mode, case, text):
    if mode == "css":
        return " ".join(normalize("NFKC", text).split()) == case["expected_text"]
    content = words(text)
    return all(words(phrase) in content for phrase in case["markdown_phrases"])


async def call(worker, name, **arguments):
    serial = worker.send("tools/call", dict(name=name, arguments=arguments))
    reply = await asyncio.wait_for(worker.receive(), 15)
    if reply["id"] != serial:
        raise ValueError("out-of-order MCP response")
    if "error" in reply or reply["result"].get("isError"):
        return None
    return reply["result"]["structuredContent"]


async def observe(worker, case, mode):
    # Do not store response bodies, page errors, credentials or request headers.
    page = await call(worker, "dashdom_navigate", url=case["url"], javascript=True,
                      view="markdown" if mode == "md" else "summary", timeout_ms=10000)
    if page is None:
        return dict(result="navigation_error", calls=1, text_bytes=None)
    if mode == "md":
        text = page["markdown"]
    else:
        reply = await call(worker, "dashdom_extract", selector=case["selector"], text_only=True, limit=1)
        if reply is None:
            return dict(result="extraction_error", calls=2, text_bytes=None)
        text = reply["texts"][0] if reply["texts"] else ""
    status = "pass" if matches(mode, case, text) else "mismatch" if text else "missing"
    return dict(result=status, calls=1 if mode == "md" else 2, text_bytes=len(text.encode("utf-8")))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def measure(binary, bundle_version):
    cases, schedule = plan(bundle_version)
    with binary.open("rb") as src:
        digest = file_digest(src, "sha256").hexdigest()
    report = dict(start=now(), sha256=digest, protocol=PROTOCOL, observations=[],
                  definitions_sha256=source_digest("cases.json"),
                  schedule_sha256=source_digest("observations.csv"),
                  expected_bundle=cases["agent"]["expected_text"])
    proc = await asyncio.create_subprocess_exec(
        str(binary), "mcp", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=2_000_000)
    worker = Worker(proc, [])
    last = {}
    try:
        report["version"] = await asyncio.wait_for(worker.handshake(), 15)
        for key, mode, repetition in schedule:
            case = cases[key]
            host = urlsplit(case["url"]).hostname
            if host in last:
                await asyncio.sleep(max(0, 1.05 + last[host] - monotonic()))
            last[host] = monotonic()
            try:
                result = await observe(worker, case, mode)
            except (TimeoutError, EOFError, OSError) as error:
                # A late reply could be mistaken for another operation.
                # Preserve the completed prefix and stop without retrying.
                report["interrupted"] = dict(case=key, mode=mode, repetition=repetition,
                                              reason=type(error).__name__)
                break
            report["observations"].append(dict(case=key, mode=mode, repetition=repetition, **result))
            print(repetition, mode, key, result["result"], flush=True)
    finally:
        report["closed"] = await worker.close()
    report["end"] = now()
    return report


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--bundle-version", help="Require this exact desktop download "
                        "(default: checked-in server.json version, original: 2.1.0)")
    args = parser.parse_args(argv)
    if args.bundle_version is None:
        # Pin the expected answer before any requests, independently of the live page.
        args.bundle_version = json.loads((ROOT / "server.json").read_bytes())["version"]
    if args.output.exists():
        parser.error("choose a new file to preserve earlier attempts")
    return args


def main():
    args = parse_args()
    print(f"Checking the desktop bundle for v{args.bundle_version}")
    report = asyncio.run(measure(args.dashdom.resolve(strict=True), args.bundle_version))
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    passed = sum(row["result"] == "pass" for row in report["observations"])
    if "interrupted" in report:
        stop = report["interrupted"]
        print(f"Interrupted on {stop['case']} ({stop['mode']}, {stop['reason']}). "
              f"Completed {len(report['observations'])} of 64 checks. No score.")
        return 1
    print(f"DashDOM {report['version']} passed {passed}/64")
    return 0 if report["closed"] and passed == 64 else 1


if __name__ == "__main__":
    raise SystemExit(main())
