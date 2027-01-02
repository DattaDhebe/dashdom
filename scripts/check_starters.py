"""Acceptance tests for the three draft issues in docs/STARTER_ISSUES.md."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_home import routes, serve

FIXTURE = routes.ROOT / "tests/fixtures/route-controls.html"
EXPECTED = {"output": "G24|Loading|false", "label": "from|to", "options": "1|2|Harbor"}


def native(binary, cases):
    files = {"/route-controls.html": FIXTURE.read_bytes()}
    with patch.dict(routes.FILES, files, clear=True), serve(routes.Fixture) as (server, origin):
        results = {}
        for case in cases:
            args = [str(binary.resolve()), "--allow-private-network", "--allow-origin", origin,
                    "navigate", origin + "/route-controls.html", "--extract", "#" + case]
            reply = subprocess.run(args, check=True, timeout=20, stdout=subprocess.PIPE)
            element, = json.loads(reply.stdout)["elements"]
            results[case] = element["text"]
        if server.requests != ["/route-controls.html"] * len(cases):
            raise ValueError("unexpected fixture requests")
        return results


def chrome(binary, cases):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as api:
        browser = api.chromium.launch(executable_path=str(binary.resolve()))
        page = browser.new_page(offline=True, service_workers="block")
        page.set_content(FIXTURE.read_text(encoding="utf-8"))
        print(f"Chrome {browser.version}")
        values = {case: page.locator("#" + case).text_content(timeout=3000) for case in cases}
        browser.close()
        return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--dashdom", type=Path)
    source.add_argument("--chrome", type=Path, help="reference check with Python Playwright")
    parser.add_argument("--case", choices=EXPECTED, help="only check one proposed fix")
    args = parser.parse_args()
    cases = [args.case] if args.case else list(EXPECTED)
    actual = native(args.dashdom, cases) if args.dashdom else chrome(args.chrome, cases)
    for case in cases:
        print(f"{case}: expected {EXPECTED[case]!r}, observed {actual[case]!r}")
    if any(actual[case] != EXPECTED[case] for case in cases):
        raise SystemExit("Unresolved control differences")


if __name__ == "__main__":
    main()
