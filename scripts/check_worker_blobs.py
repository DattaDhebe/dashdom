"""Compare classic Blob workers on local pages, with no network script or public study credit."""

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
    "control": ("'none'", 'show("Platform 7");', "Platform 7"),
    "reply": ("blob:", """
        const url = source("onmessage = e => { postMessage(name + ' / ' + (e.data + 2)); close(); }");
        const job = new Worker(url, {name:"G24"});
        job.onmessage = e => show(e.data);
        job.onerror = failed;
        job.postMessage(5);
    """, "G24 / 7"),
    "revoke": ("blob:", """
        const url = source("postMessage('G24 ready'); close();");
        const job = new Worker(url);
        URL.revokeObjectURL(url);
        job.onmessage = e => show(e.data);
        job.onerror = failed;
    """, "G24 ready"),
    "blocked_pair": ("'none'", """
        const seen = new Set();
        const url = source("postMessage('Unexpected'); close();");
        for (let i = 0; i < 2; ++i) {
            const job = new Worker(url);
            job.onmessage = () => show("Unexpected");
            job.onerror = e => {
                e.preventDefault();
                seen.add(e.target);
                if (seen.size === 2) show("Use printed timetable");
            };
        }
    """, "Use printed timetable"),
}


def page(policy, script):
    return f"""<!doctype html><meta charset=utf-8>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; worker-src {policy}; img-src data:">
<link rel="icon" href="data:,"><output>Wait</output>
<script>
const out = document.querySelector('output');
function show(value) {{
    out.textContent = out.id ? "Multiple results" : value;
    out.id = "done";
}}
function failed(e) {{ e.preventDefault(); show("Unavailable"); }}
function source(code) {{
    return URL.createObjectURL(new Blob([code], {{type:"text/javascript"}}));
}}
try {{ {script} }} catch {{ show("Unavailable"); }}
</script>""".encode()


PAGES = {name: page(policy, script) for name, (policy, script, _) in CASES.items()}
EXPECTED = {name: {"static": ["Wait"], "scripted": [answer]} for name, (_, _, answer) in CASES.items()}


def measure(reader):
    checks = {}
    for name, steps in EXPECTED.items():
        row = checks[name] = dict(phase="startup", passed=False)
        with fixture(name, document=PAGES[name]) as (origin, trace):
            passed = reader(origin, steps, row)
        row["requests"] = len(trace)
        if trace != ["/", "/"]:
            row["phase"] = "requests"
        elif passed:
            row.update(phase="complete", passed=True)
    return checks


def report(hashes, checks):
    return dict(mode="classic_blob_workers", public_corpus_credit=0,
                pages={name: sha256(body).hexdigest() for name, body in PAGES.items()},
                expected=EXPECTED, binaries=hashes, checks=checks,
                passed={engine: sum(item["passed"] for item in cases.values())
                        for engine, cases in checks.items()})


def verify(before, after):
    def require(condition):
        if not condition:
            raise ValueError("unexpected Blob worker evidence")

    hashes = before["binaries"]
    require(hashes["dashdom"] != after["binaries"]["dashdom"])
    require(hashes["chrome"] == after["binaries"]["chrome"])
    for trial, fixed in ((before, False), (after, True)):
        pins = trial["binaries"]
        require(set(pins) == {"chrome", "dashdom"} and len(set(pins.values())) == 2)
        require(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in pins.values()))
        checks = {}
        for engine in ENGINES:
            version = trial["checks"][engine]["control"]["version"]
            require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version))
            if engine != "dashdom":
                require(version == before["checks"][engine]["control"]["version"])
            checks[engine] = {}
            for name in EXPECTED:
                passed = fixed or engine != "dashdom" or name == "control"
                checks[engine][name] = dict(version=version, passed=passed, requests=2,
                                            phase="complete" if passed else "scripted")
        # Keep JSON booleans distinct from numeric counts.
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
            parser.error("offline verification only takes two reports")
        try:
            verify(*(json.loads(path.read_bytes()) for path in args.verify))
        except (KeyError, TypeError, AttributeError, ValueError, OSError):
            parser.error("invalid or mismatched Blob worker reports")
        print("Verified four cases, five engines and two document GETs per case.")
        return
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


if __name__ == "__main__":
    sys.exit(main())
