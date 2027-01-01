"""Check page-script reads from connected about:blank frames over loopback.

python -B scripts/check_frame_reads.py BINARY [--chrome PATH] [--all-browsers] [--output NEW.json]
python -B scripts/check_frame_reads.py --verify BEFORE.json AFTER.json [--all-browsers]
"""

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
# These adapters already read button and output text before and after a
# "Show London time" click. The frames below hold HTML only. All scripts
# run in the outer document and do not depend on the timing of frame loads.
from check_date_reads import BUTTON, EXTRA, INDEX, native, reference
from check_scheduled_callbacks import digest, launch
from compat.mdbook import fixture


# Compare two ways to parse exactly the same timetable. A scratch document's
# base and identifiers must never leak into queries on the main document.
BOARD = """
    const header = '<!doctype html><base href="/boards/"><title>North</title>';
    const body = '<main id="board"><a href="express">G24</a></main>';
"""
READ_BOARD = """
    const link = board.querySelector("#board a");
    if (document.getElementById("board") || new URL(document.baseURI).pathname !== "/station/" ||
        link.ownerDocument !== board) throw Error();
    return [board.title, link.textContent, new URL(link.href).pathname].join(" · ");
"""
SCRIPTS = {
    "parser": BOARD + """
    const board = new DOMParser().parseFromString(header + body, "text/html");
""" + READ_BOARD,
    "write": BOARD + """
    const frame = scratch();
    const board = frame.contentWindow.document;
    board.open();
    board.write(header);
    board.write(body);
    board.close();
    if (frame.contentDocument !== board || board.defaultView !== frame.contentWindow) throw Error();
""" + READ_BOARD,
    "copy": """
    const draft = scratch().contentDocument;
    const ticket = draft.createElement("span");
    ticket.id = "ticket";
    draft.body.appendChild(ticket);
    ticket.textContent = ["E12", "Platform", 7].join(" ");
    if (ticket.ownerDocument !== draft || document.getElementById("ticket")) throw Error();
    const copy = document.importNode(draft.getElementById("ticket"), true);
    output.replaceChildren(copy);
    ticket.textContent = "Expired";
    if (copy.ownerDocument !== document || document.getElementById("ticket") !== copy ||
        ticket.parentNode !== draft.body) throw Error();
    return copy;
""",
    "preview": """
    const draft = scratch().contentDocument;
    draft.body.innerHTML = '<section><h2>London</h2><time>08:25</time></section>';
    return draft.querySelector("h2").textContent + " " + draft.querySelector("time").textContent;
""",
    "reinsert": """
    const frame = scratch(), inbound = frame.contentDocument;
    inbound.body.innerHTML = "<b>Inbound</b>";
    const first = inbound.body.textContent;
    frame.remove();
    if (frame.contentDocument !== null || frame.contentWindow !== null) throw Error();
    document.body.appendChild(frame);
    const outbound = frame.contentDocument;
    if (!outbound || outbound === inbound || outbound.body.hasChildNodes()) throw Error();
    outbound.body.innerHTML = "<b>Outbound</b>";
    return first + " → " + outbound.body.textContent;
""",
}
EXPECTED = {
    "parser": {"static": ["Wait"], "scripted": ["North · G24 · /boards/express"]},
    "write": {"static": ["Wait"], "scripted": ["North · G24 · /boards/express"]},
    "copy": {"static": ["Wait"], "scripted": ["E12 Platform 7"]},
    "preview": {"static": [BUTTON, "Wait"], "scripted": [BUTTON, "UTC 07:25"],
                "click": [BUTTON, "London 08:25"]},
    "reinsert": {"static": ["Wait"], "scripted": ["Inbound → Outbound"]},
}


def page(name):
    button = f'<button type="button">{BUTTON}</button>' if name == "preview" else ""
    begin = ('output.textContent = ["UTC", "07:25"].join(" "); document.querySelector("button").onclick = read;'
             if button else "read();")
    create = "" if name == "parser" else """
function scratch() {
    const frame = document.createElement("iframe");
    frame.hidden = true;
    document.body.appendChild(frame);
    return frame;
}
"""
    return ("""<!doctype html><meta charset="utf-8"><base href="/station/"><link rel="icon" href="data:,">
""" + button + """<output>Wait</output><script>
const output = document.querySelector("output");
""" + create + """
function ticket() {
""" + SCRIPTS[name] + """
}
function read() {
    try {
        const value = ticket();
        if (typeof value === "string") output.textContent = value;
    } catch { output.textContent = "Unavailable"; }
}
""" + begin + "</script>").encode()


PAGES = {name: page(name) for name in SCRIPTS}


def evaluate(reader):
    checks = {}
    for name, steps in EXPECTED.items():
        row = checks[name] = dict(phase="startup", passed=False, observations=0)
        with fixture({INDEX: PAGES[name]}) as (origin, trace):
            try:
                passed = reader(origin, steps, row)
            except Exception:
                passed = False
                row["error"] = "adapter"
        if trace != [INDEX, INDEX]:
            row["phase"] = "requests"
        elif passed and row["observations"] == len(steps):
            row.update(phase="complete", passed=True)
        row["requests"] = len(trace)
    return checks


def report(hashes, checks):
    counts = {engine: sum(row["passed"] for row in rows.values()) for engine, rows in checks.items()}
    return dict(mode="frame_reads_loopback", public_corpus_credit=0,
                page_sha256={name: sha256(page).hexdigest() for name, page in PAGES.items()},
                expected_sha256=sha256(json.dumps(EXPECTED, sort_keys=True).encode()).hexdigest(),
                binary_sha256=hashes, checks=checks, passed_tasks=counts, tasks=len(EXPECTED),
                passed=all(count == len(EXPECTED) for count in counts.values()))


def verify(before, after, all_browsers=False):
    """Verify the parser control and four distinct repairs against the same reference."""
    def require(condition):
        if not condition:
            raise ValueError("invalid frame read comparison")

    require(before["binary_sha256"]["dashdom"] != after["binary_sha256"]["dashdom"])
    for trial, fixed in ((before, False), (after, True)):
        hashes = trial["binary_sha256"]
        require(set(hashes) == {"dashdom", "chrome"} or (fixed and set(hashes) == {"dashdom"}))
        require(len(set(hashes.values())) == len(hashes))
        require(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes.values()))
        extra = set(trial["checks"]) - set(hashes)
        if extra or (all_browsers and fixed):
            require(extra == set(EXTRA) and "chrome" in hashes)
        checks = {}
        for engine in (*hashes, *extra):
            version = trial["checks"][engine]["parser"]["version"]
            if engine == "dashdom":
                require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version))
            else:
                require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version))
                if engine in before["checks"]:
                    require(version == before["checks"][engine]["parser"]["version"])
            if engine == "chrome":
                require(hashes["chrome"] == before["binary_sha256"]["chrome"])
            checks[engine] = {}
            for name, steps in EXPECTED.items():
                passed = fixed or engine != "dashdom" or name == "parser"
                row = checks[engine][name] = dict(version=version, passed=passed, requests=2,
                                                  observations=len(steps), phase="complete")
                if not passed:
                    row.update(phase=next(reversed(steps)), error="unavailable")
        require(json.dumps(trial, sort_keys=True) == json.dumps(report(hashes, checks), sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--all-browsers", action="store_true",
                        help="Run or require Chrome, Edge, Firefox and WebKit on the candidate")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    args = parser.parse_args()
    if args.verify:
        if args.binary or args.chrome or args.output:
            parser.error("offline verification accepts only two reports")
        try:
            verify(*(json.loads(path.read_bytes()) for path in args.verify), all_browsers=args.all_browsers)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            parser.error("invalid frame read comparison or mismatched inputs")
        print("Verified parser control, Chrome reference, four frame reads and identical inputs.")
        return 0
    if args.all_browsers and not args.chrome:
        parser.error("--all-browsers requires --chrome PATH for a fresh trial")
    if not args.binary or (args.output and args.output.exists()):
        parser.error("provide a DashDOM binary and choose a new report path")
    binary = args.binary.resolve(strict=True)
    hashes = {"dashdom": digest(binary)}
    checks = {"dashdom": evaluate(lambda *a: asyncio.run(native(binary, *a)))}
    if digest(binary) != hashes["dashdom"]:
        parser.error("DashDOM binary changed")
    if args.chrome:
        from playwright.sync_api import sync_playwright
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = digest(chrome)
        with sync_playwright() as pw:
            for name in (("chrome", *EXTRA) if args.all_browsers else ("chrome",)):
                with launch(pw, name, chrome if name == "chrome" else None) as browser:
                    checks[name] = evaluate(lambda *a: reference(browser, *a))
        if digest(chrome) != hashes["chrome"]:
            parser.error("Chrome binary changed")
    result = report(hashes, checks)
    output = json.dumps(result, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(output)
    else:
        sys.stdout.write(output)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
