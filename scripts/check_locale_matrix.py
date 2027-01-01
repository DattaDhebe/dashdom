"""Compare page Intl.DateTimeFormat with Node's built-in ICU over loopback.

Python 3.11+, full-ICU Node (reference: v24.22.3, ICU 78.3), no npm dependencies.
python -B scripts/check_locale_matrix.py BINARY [--node PATH] [--output NEW.json]
python -B scripts/check_locale_matrix.py --verify REPORT.json [--binary PATH]

The offline check pins the full ICU 78.3 result digest, optionally hashing a local
executable. It runs neither engine. No time-zone or website coverage is inferred.
"""

import argparse
import asyncio
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_scheduled_callbacks import digest
from compat.mcp_reads import call
from compat.mdbook import fixture
from compat.soak import Worker


# Only the tags are inputs. In particular the oracle never sees DashDOM patterns.
TABLE = Path(__file__).resolve().parents[1] / "src/script/date_patterns.tsv"
LOCALES = [line.partition("\t")[0] for line in TABLE.read_text(encoding="utf-8").strip().split("\n")]
INSTANTS = ["2024-02-29T00:08:06.027Z", "2031-09-07T12:34:56.789Z", "2001-12-31T23:59:58.309Z"]
DATE = dict(year="numeric", month="numeric", day="numeric")
TIME = dict(hour="numeric", minute="numeric", second="numeric")
STYLES = ("short", "medium", "long", "full")
FORMATS = {
    "default": {}, "numeric": DATE, "padded": dict(year="numeric", month="2-digit", day="2-digit"),
    "compact": dict(year="2-digit", month="2-digit", day="2-digit"),
    **{"month_" + width: dict(month=width) for width in ("narrow", "short", "long")},
    "weekday": dict(weekday="long"), "initial": dict(weekday="narrow"),
    "heading": dict(DATE, month="long", weekday="short"),
    "abbreviated": dict(DATE, month="short"), "month_year": dict(year="numeric", month="long"),
    **{"date_" + style: dict(dateStyle=style) for style in STYLES},
    **{"time_" + style: dict(timeStyle=style) for style in STYLES},
    "appointment": dict(dateStyle="short", timeStyle="short"),
    "schedule": dict(dateStyle="full", timeStyle="medium"),
    **{cycle: dict(hour="2-digit", minute="2-digit", hourCycle=cycle) for cycle in ("h11", "h12", "h23", "h24")},
    "twelve": dict(TIME, hour12=True), "twenty_four": dict(TIME, hour12=False),
    "milliseconds": dict(TIME, fractionalSecondDigits=3),
    "timestamp": dict(DATE, **TIME, weekday="short"),
    "ticket": dict(year="numeric", month="2-digit", day="2-digit", hour="2-digit", minute="2-digit", hourCycle="h23"),
    "hour": dict(hour="numeric"),
}
BATCH = 8
CASES = len(LOCALES) * len(FORMATS) * len(INSTANTS)
PAGES = CASES // (BATCH * len(INSTANTS))
# Canonical JSON of all ordered [format, formatToParts] pairs from the reference.
# Used only for offline verification. Fresh runs always execute the oracle.
REFERENCE = "c3e68a49124061962356ef119cda50df110fd165109e73f9943a16487813fc8d"

# This exact function runs in each page and in the independent Node process.
# Do not reconstruct format() from parts. Their whitespace can differ.
READ = """
function read(locale, options, instants) {
    const dates = instants.map(value => new Date(value));
    const rows = [];
    for (const fields of options) {
        let formatter;
        try { formatter = new Intl.DateTimeFormat(locale, {timeZone:"UTC", ...fields}); }
        catch { formatter = null; }
        for (const date of dates) {
            try { rows.push([formatter.format(date), formatter.formatToParts(date)]); }
            catch { rows.push(null); }
        }
    }
    return rows;
}
"""
ORACLE = READ + """
const batches = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const {node, icu, cldr} = process.versions;
for (const [locale] of batches) {
    if (new Intl.DateTimeFormat(locale).resolvedOptions().locale !== locale) throw Error();
}
const rows = batches.flatMap(batch => read(...batch));
process.stdout.write(JSON.stringify({versions:{node, icu, cldr}, rows}));
"""
# MCP visible text normalizes whitespace and clips each element at 1,000
# characters. JSON escapes preserve literal and nonbreaking spaces exactly.
RENDER = r"""
const data = JSON.stringify(rows).replace(/\s/g, c => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
for (let i = 0; i < data.length; i += 750) {
    const output = document.createElement("output");
    output.textContent = data.slice(i, i + 750);
    document.body.appendChild(output);
}
"""


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def batches():
    if (len(set(LOCALES)) != 28 or len(LOCALES) != 28 or len(FORMATS) % BATCH or
            not all(re.fullmatch("[a-z]{2}-[A-Z]{2}", locale) for locale in LOCALES)):
        raise ValueError("unexpected locale matrix")
    options = list(FORMATS.values())
    return [[tag, options[start:start+BATCH], INSTANTS]
            for tag in LOCALES for start in range(0, len(options), BATCH)]


def pages():
    return {f"{i}.html": (f'<!doctype html><meta charset="utf-8"><body><script>{READ}'
                          f'const rows = read(...{encoded(batch).decode()});{RENDER}</script>').encode()
            for i, batch in enumerate(batches())}


def reference(node):
    env = {key: value for key, value in os.environ.items() if key.upper() not in ("NODE_OPTIONS", "NODE_ICU_DATA")}
    run = subprocess.run([node, "-e", ORACLE], input=encoded(batches()), capture_output=True,
                         env=env, timeout=30, check=True)
    oracle = json.loads(run.stdout)
    if len(oracle["rows"]) != CASES or any(row is None for row in oracle["rows"]):
        raise ValueError("incomplete Node reference")
    return oracle


async def candidate(binary, origin, files):
    proc = await asyncio.create_subprocess_exec(
        binary, "--allow-private-network", "--allow-origin", origin, "mcp",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    worker = Worker(proc, [])
    rows = []
    try:
        version = await asyncio.wait_for(worker.handshake(), 30)
        for name in files:
            url = origin + "/" + name
            page = await call(worker, "dashdom_navigate", url=url, javascript=True, view="summary")
            batch = None
            if page and page["url"] == url:
                output = await call(worker, "dashdom_extract", selector="output", text_only=True)
                if output and output["url"] == url and output["texts"]:
                    try:
                        batch = json.loads("".join(output["texts"]))
                    except json.JSONDecodeError:
                        pass
            # Account for every scheduled case exactly once, including missing pages.
            if not isinstance(batch, list) or len(batch) != BATCH * len(INSTANTS):
                batch = ["mcp"] * (BATCH * len(INSTANTS))
            rows.extend(batch)
        return version, rows
    finally:
        if not await worker.close():
            raise RuntimeError("MCP shutdown failed")


def category(actual, expected):
    if actual == "mcp":
        return "mcp"
    if actual is None:
        return "exception"
    if actual[0] == expected[0]:
        return "exact" if actual[1] == expected[1] else "parts_only"
    return "format_only" if actual[1] == expected[1] else "both"


def report(versions, hashes, results, counts, failures, requests):
    inputs = sha256(ORACLE.encode() + b"\0" + b"\0".join(pages().values())).hexdigest()
    return dict(mode="locale_matrix_mcp_loopback", public_corpus_credit=0, time_zone="UTC",
                locales=LOCALES, formats=len(FORMATS), instants=INSTANTS, cases=CASES,
                pages=PAGES, requests=requests, input_sha256=inputs, versions=versions,
                binary_sha256=hashes, result_sha256=results, outcomes=counts,
                failures_by_locale=failures, passed=counts.get("exact") == CASES and requests == PAGES)


def compare(binary, node):
    hashes = {"dashdom": digest(binary), "node": digest(node)}
    oracle = reference(node)
    files = pages()
    with fixture(files) as (origin, trace):
        version, rows = asyncio.run(candidate(binary, origin, files))
    if hashes != {"dashdom": digest(binary), "node": digest(node)}:
        raise ValueError("executable changed during comparison")
    if trace != list(files):
        raise ValueError("unexpected loopback requests")
    counts, failures = Counter(), {}
    for i, (actual, expected) in enumerate(zip(rows, oracle["rows"], strict=True)):
        outcome = category(actual, expected)
        counts[outcome] += 1
        if outcome != "exact":
            option, instant = divmod(i, len(INSTANTS))
            locale, index = divmod(option, len(FORMATS))
            group = failures.setdefault(LOCALES[locale], {}).setdefault(outcome, {})
            group.setdefault(list(FORMATS)[index], []).append(instant)
    results = {name: sha256(encoded(values)).hexdigest() for name, values in
               (("node", oracle["rows"]), ("dashdom", rows))}
    return report(dict(oracle["versions"], dashdom=version), hashes, results, counts, failures, len(trace))


def verify(trial, binary=None):
    """Check complete input coverage, result equality and a closed report schema."""
    def require(condition):
        if not condition:
            raise ValueError("invalid locale comparison")

    versions = trial["versions"]
    require(set(versions) == {"dashdom", "node", "icu", "cldr"})
    for key, version in versions.items():
        require(re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?" if key in ("icu", "cldr")
                             else r"[0-9]+\.[0-9]+\.[0-9]+", version))
    hashes, results = trial["binary_sha256"], trial["result_sha256"]
    for pair in (hashes, results):
        require(set(pair) == {"dashdom", "node"})
        require(all(re.fullmatch("[0-9a-f]{64}", value) for value in pair.values()))
    require(hashes["dashdom"] != hashes["node"])
    require(results["dashdom"] == results["node"] == REFERENCE)
    if binary:
        require(hashes["dashdom"] == digest(binary))
    require(encoded(trial) == encoded(report(versions, hashes, results, {"exact": CASES}, {}, PAGES)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, nargs="?")
    parser.add_argument("--node", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--binary", type=Path, help="also verify the recorded DashDOM executable hash offline")
    args = parser.parse_args()
    if args.verify:
        if args.candidate or args.node or args.output:
            parser.error("offline verification takes a report and optional --binary only")
        try:
            verify(json.loads(args.verify.read_bytes()), args.binary)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            parser.error("incomplete or invalid locale comparison")
        print(f"Verified {CASES} exact format and parts pairs across {len(LOCALES)} locales.")
        return 0
    node = args.node or shutil.which("node")
    if not args.candidate or args.binary or not node or (args.output and args.output.exists()):
        parser.error("provide a DashDOM binary, a local Node installation and a new report path")
    trial = compare(args.candidate.resolve(strict=True), Path(node).resolve(strict=True))
    data = json.dumps(trial, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(data)
    else:
        sys.stdout.write(data)
    return 0 if trial["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
