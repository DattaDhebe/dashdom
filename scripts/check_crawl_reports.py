"""Cross-check crawler and session reports for one development build, offline."""

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_crawl_reference import BEFORE, DEPTHS, HEADINGS, MARKER, ORDER, result


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(folder, name):
    return json.loads((folder / name).read_bytes())


def check_exports(report, incremental):
    rows = report["exports"]
    require(report["passed"] is True and len(rows) == 3, "missing completed export")
    require({row["format"] for row in rows} == {"jsonl", "csv", "markdown"}, "export formats")
    for row in rows:
        label = row["format"]
        require(row["identical_bytes"] is True and row["bytes"] > 0, f"{label} output")
        require(row["pages"] == 3 and row["committed_before_interrupt"] == 2
                and row["records_before_interrupt"] == (1 if incremental else 2),
                f"{label} interrupted prefix")
        require(row["gets"]["resume"] == {"/robots.txt": 1, "/pending": 1}
                and row["replayed_uncommitted_gets"] == {"/pending": 1}, f"{label} resume")
        expected = {"/robots.txt": 1, "/map.xml": 1, "/seed": 1, "/first": 1, "/pending": 1}
        for phase in (["baseline"] if incremental else []) + ["clean", "interrupt"]:
            require(row["gets"][phase] == expected, f"{label} {phase}")


def check_overlap(report):
    count = report["sessions"]
    rounds = report["rounds_passed"]
    require(count == 100 and report["sessions_per_worker"] == [25] * 4, "worker capacity")
    require(report["phase"] == "complete" and report["clean_exit"] is True
            and report["peak_open_sessions"] == count
            and report["peak_pending_initial_requests"] == count, "missing simultaneous requests")
    require(rounds == report["rounds_started"] == report["requested_rounds"] and rounds > 0,
            "incomplete rounds")
    n = count * rounds
    require(report["requests"] == 3 * n and report["samples_started"] == report["samples_passed"] == n
            and report["samples_failed"] == report["samples_incomplete"] == 0, "missing session samples")
    require(report["checks"] == {stage: n for stage in
            ("open", "interact", "revisit", "close", "reopen", "release")}, "session checks")
    rss = report["sampled_worker_rss_bytes"]
    require(rss["samples"] == 2 * rounds + 1 and rss["unavailable"] == 0
            and 0 < rss["peak"] <= report["rss_limit_mib"] * 2**20, "worker memory")


def check_concurrency(folder, windows):
    sessions = load(folder, "sessions-windows.json")
    overlap = load(folder, "overlap-windows.json")
    sockets = load(folder, "connections-windows.json")
    for sample in (sessions, overlap, sockets):
        require(sample["executable_sha256"] == windows and sample["status"] == "passed"
                and sample["origin"] == "loopback", "mismatched or failed Windows check")
    require(sessions["clean_exit"] is True and sessions["processes"] == 1
            and sessions["sessions"] == sessions["peak_pending_initial_requests"] == 10
            and sessions["requests"] == sessions["verified_requests"] == 30
            and sessions["checks"] == {stage: 10 for stage in
                ("open", "interact", "revisit", "close", "reopen", "release")}, "single worker")
    check_overlap(overlap)
    require(sockets["gets"] == 15 > sockets["connections"] == sockets["peer_eof_before_shutdown"]
            and sockets["parallel_fetches"] == 4 and 1 <= sockets["idle_after_fetches"] <= 2,
            "connection reuse and cleanup")


def verify(folder):
    for kind in ("full", "incremental"):
        check_exports(load(folder, f"exports-{kind}.json"), kind == "incremental")

    windows = load(folder, "timing/report.json")["browsers"]["dashdom"]["sha256"]
    linux = load(folder, "sessions.json")["executable_sha256"]
    for name, digest in (("linux", linux), ("windows", windows)):
        raw = (folder / f"crawl-{name}.json").read_bytes()
        report = json.loads(raw)
        require(re.fullmatch("[0-9a-f]{64}", digest) and report["engine_sha256"] == digest,
                f"{name} executable mismatch")
        require(report["query_redacted"] is True and MARKER.encode() not in raw and b"127.0.0.1" not in raw,
                f"{name} redaction")
        expected = result(ORDER, DEPTHS, HEADINGS, BEFORE, 1)
        require(report["dashdom"] == expected, f"{name} crawl")
        if name == "windows":
            require(set(report["references"]) == {"chrome", "edge", "firefox"}, "missing reference")
        for browser, ref in report["references"].items():
            require(ref["version"] and ref["observed"] == expected, f"{name} {browser} crawl")

    for name, key in (("playwright-linux", "binary_sha256"), ("local-actions", "dashdom_sha256"),
                      ("startup-linux", "executable_sha256")):
        require(load(folder, name + ".json")[key] == linux, f"{name} executable mismatch")
    check_concurrency(folder, windows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--concurrency", action="store_true", help="check only the Windows session and socket trials")
    args = parser.parse_args()
    if args.concurrency:
        check_concurrency(args.folder, load(args.folder, "timing/report.json")["browsers"]["dashdom"]["sha256"])
        print("Verified ten sessions, 100 overlapping sessions and socket cleanup")
    else:
        verify(args.folder)
        print("Verified six exports, three reference browsers, session overlap and socket cleanup")
