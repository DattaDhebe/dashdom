"""Compare five document-local message channel workflows on loopback (Python 3.11+)."""

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_blob_reads import EXTRA, digest, fixture, launch, native, reference


ENGINES = ("dashdom", "chrome", *EXTRA)
CASES = {
    "control": ('show(["Platform", 7].join(" "));', "Platform 7"),
    "reply": ("""
        const {port1: desk, port2: board} = new MessageChannel();
        const booking = {train: "G24", route: {stops: ["Tokyo", "Kyoto"]}, platform: 7};
        desk.onmessage = e => {
            const ticket = e.data;
            if (!(e instanceof MessageEvent) || e.target !== desk || e.ports.length ||
                booking.route.stops[0] !== "Tokyo") return show("Invalid reply");
            show([ticket.train, ticket.stop, ticket.platform].join(" / "));
        };
        board.onmessage = e => {
            const request = e.data;
            request.route.stops[0] = "Osaka";
            board.postMessage({train: request.train, stop: request.route.stops[1],
                               platform: request.platform});
        };
        desk.postMessage(booking);
        booking.route.stops[1] = "Changed";
        booking.platform = 0;
    """, "G24 / Kyoto / 7"),
    "start": ("""
        const {port1: inbox, port2: sender} = new MessageChannel();
        const log = [];
        inbox.addEventListener("message", e => {
            log.push(e.data);
            if (e.data === "arrive") queueMicrotask(() => log.push("unload"));
            if (e.data === "depart") show(log.join(" > "));
        });
        sender.postMessage("arrive");
        sender.postMessage("depart");
        // Leave the inbox paused until the sender receives a separate signal.
        sender.onmessage = e => {
            log.push(e.data);
            inbox.start();
            inbox.start();
        };
        inbox.postMessage("open");
    """, "open > arrive > unload > depart"),
    "close": ("""
        const old = new MessageChannel(), active = new MessageChannel();
        const updates = [];
        old.port1.onmessage = old.port2.onmessage = e => updates.push(e.data);
        old.port1.close();
        old.port1.close();
        old.port1.postMessage("stale outbound");
        old.port2.postMessage("stale inbound");
        // The replacement channel stays usable. All signals use local port tasks.
        active.port1.onmessage = e => {
            updates.push(e.data);
            show(updates.join(" / "));
        };
        active.port2.postMessage(["Gate", "B"].join(" "));
    """, "Gate B"),
    "yield": ("""
        const {port1, port2} = new MessageChannel();
        const departures = ["08:15", "08:45", "09:10"];
        const ready = [];
        // One slice per task. A promise commits each slice before the next one.
        port1.onmessage = () => {
            if (departures.length === 0) {
                show(ready.join(", "));
                return;
            }
            const time = departures.shift();
            port2.postMessage(null);
            Promise.resolve().then(() => ready.push(time));
        };
        port2.postMessage(null);
        Promise.resolve().then(() => ready.push("Today"));
    """, "Today, 08:15, 08:45, 09:10"),
}


def page(script):
    return f"""<!doctype html><meta charset=utf-8>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; img-src data:">
<link rel="icon" href="data:,"><output>Wait</output>
<script>
const out = document.querySelector('output');
function show(value) {{
    out.textContent = out.id ? "Multiple results" : value;
    out.id = "done";
}}
try {{ {script} }} catch {{ show("Unavailable"); }}
</script>""".encode()


PAGES = {name: page(script) for name, (script, _) in CASES.items()}
EXPECTED = {name: {"static": ["Wait"], "scripted": [answer]} for name, (_, answer) in CASES.items()}


def measure(reader):
    checks = {}
    for name, steps in EXPECTED.items():
        row = checks[name] = dict(phase="startup", passed=False)
        with fixture(name, document=PAGES[name]) as (origin, trace):
            try:
                passed = reader(origin, steps, row)
            except Exception:
                # Preserve a failed attempt without recording the browser's error text.
                passed = False
                row["error"] = "adapter"
        row["requests"] = len(trace)
        if trace != ["/", "/"]:
            row["phase"] = "requests"
        elif passed:
            row.update(phase="complete", passed=True)
    return checks


def report(hashes, checks):
    return dict(mode="message_channels_loopback", public_corpus_credit=0,
                page_sha256={k: sha256(v).hexdigest() for k, v in PAGES.items()},
                expected_sha256=sha256(json.dumps(EXPECTED, sort_keys=True).encode()).hexdigest(),
                binary_sha256=hashes, checks=checks,
                passed={engine: sum(item["passed"] for item in cases.values())
                        for engine, cases in checks.items()})


def verify(before, after):
    """Check both complete observations against the same pages, answers and reference versions."""
    def require(condition):
        if not condition:
            raise ValueError("unexpected message channel evidence")

    hashes = before["binary_sha256"]
    require(hashes["dashdom"] != after["binary_sha256"]["dashdom"])
    require(hashes["chrome"] == after["binary_sha256"]["chrome"])
    for trial, fixed in ((before, False), (after, True)):
        pins = trial["binary_sha256"]
        require(set(pins) == {"chrome", "dashdom"} and len(set(pins.values())) == 2)
        require(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in pins.values()))
        checks = {}
        for engine in ENGINES:
            version = trial["checks"][engine]["control"]["version"]
            if engine == "dashdom":
                require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version))
            else:
                require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version))
                require(version == before["checks"][engine]["control"]["version"])
            checks[engine] = {}
            for name in EXPECTED:
                passed = fixed or engine != "dashdom" or name == "control"
                checks[engine][name] = dict(version=version, passed=passed, requests=2,
                                            phase="complete" if passed else "scripted")
        # Compare JSON types as well as values, including zero public study credit.
        require(json.dumps(trial, sort_keys=True) == json.dumps(report(pins, checks), sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", nargs=2, type=Path)
    parser.add_argument("--dashdom", type=Path)
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.verify:
        if args.dashdom or args.chrome or args.output:
            parser.error("offline verification accepts only two reports")
        try:
            verify(*(json.loads(path.read_bytes()) for path in args.verify))
        except (KeyError, TypeError, AttributeError, ValueError, OSError, RecursionError):
            parser.error("invalid or mismatched message channel reports")
        print("Verified five cases, five engines and two document GETs per case.")
        return 0
    if args.dashdom and not args.chrome and not args.output:
        binary = args.dashdom.resolve(strict=True)
        cases = measure(lambda *a: asyncio.run(native(binary, *a)))
        print(json.dumps(cases, sort_keys=True))
        return int(not all(row["passed"] for row in cases.values()))
    if not (args.dashdom and args.chrome and args.output) or args.output.exists():
        parser.error("supply --dashdom alone, or both executables and a new output path")
    from playwright.sync_api import sync_playwright
    paths = dict(dashdom=args.dashdom.resolve(strict=True), chrome=args.chrome.resolve(strict=True))
    hashes = {engine: digest(path) for engine, path in paths.items()}
    checks = dict(dashdom=measure(lambda *a: asyncio.run(native(paths["dashdom"], *a))))
    with sync_playwright() as pw:
        for engine in ENGINES[1:]:
            with launch(pw, engine, paths.get(engine)) as browser:
                checks[engine] = measure(lambda *a: reference(browser, *a))
    if hashes != {engine: digest(path) for engine, path in paths.items()}:
        parser.error("executable changed")
    result = report(hashes, checks)
    with args.output.open("x", encoding="utf8", newline="\n") as stream:
        stream.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(result["passed"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
