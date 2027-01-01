"""Check the published Angular and Lit tasks with Edge, Firefox and WebKit.

Run after check_spa_builds.py --build. Use --verify FILE to recheck a
saved comparison against the published fixtures without starting browsers.
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_angular_http as http
import check_lit as template
from check_scheduled_callbacks import launch


RESULTS = Path(__file__).resolve().parents[1] / "docs/results/framework-clients"
ENGINES = ("edge", "firefox", "webkit")


def record(inputs, checks):
    return dict(mode="framework_references_loopback", public_corpus_credit=0,
                angular_inputs_sha256=inputs, lit_inputs_sha256=template.source_pins(), checks=checks)


def verify(report, angular, lit):
    # Validate the underlying controls as well as the shared input digests.
    http.verify(json.loads((RESULTS / "angular-before.json").read_bytes()), angular)
    template.verify(json.loads((RESULTS / "lit-before.json").read_bytes()), lit)
    if (angular["binary_sha256"] != lit["binary_sha256"]
            or "chrome" not in angular["binary_sha256"]
            or any(angular["versions"][key].removeprefix("dashdom ") != lit["checks"][key]["render"]["version"]
                   for key in ("dashdom", "chrome"))):
        raise ValueError("Mismatched Chrome or DashDOM builds")

    expected = {}
    for name in ENGINES:
        version = report["checks"][name]["version"]
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
            raise ValueError("Invalid reference version")
        expected[name] = dict(version=version, angular=angular["checks"]["chrome"],
                              lit={key: dict(row, version=version) for key, row in lit["checks"]["chrome"].items()})
    # Preserve JSON types, including booleans versus integers.
    if json.dumps(report, sort_keys=True) != json.dumps(record(angular["inputs_sha256"], expected), sort_keys=True):
        raise ValueError("Reference inputs, request counts or outcomes differ")


def measure(archives):
    from playwright.sync_api import sync_playwright

    files, pages = http.build()
    script = template.runtime(archives)
    checks = {}
    with sync_playwright() as pw:
        for name in ENGINES:
            with launch(pw, name, None) as browser:
                checks[name] = dict(
                    version=browser.version,
                    angular={mode: http.attempt(http.reference, browser, files, pages[mode])
                             for mode in http.BACKENDS},
                    lit=template.evaluate(script, lambda *args: template.reference(browser, *args)))
    return record(http.pins(files, pages), checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify", type=Path, help="Validate a saved report offline")
    mode.add_argument("--archives", type=Path, help="Directory with the pinned lit-html archive")
    parser.add_argument("--output", type=Path, help="New JSON report for a browser run")
    args = parser.parse_args()
    if args.verify and args.output:
        parser.error("--output requires --archives")
    if args.output and args.output.exists():
        parser.error("choose a new report path")
    if args.verify:
        try:
            report = json.loads(args.verify.read_bytes())
        except (OSError, ValueError):
            parser.error("Expected a readable JSON report")
    else:
        report = measure(args.archives)
        data = json.dumps(report, indent=2) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as out:
                out.write(data)
        else:
            sys.stdout.write(data)

    try:
        verify(report, json.loads((RESULTS / "angular-after.json").read_bytes()),
               json.loads((RESULTS / "lit-after.json").read_bytes()))
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        parser.error("Invalid reference report or mismatch with the published comparison")
    print("Verified five local workflows in each of Edge, Firefox and WebKit.", file=sys.stderr)


if __name__ == "__main__":
    main()
