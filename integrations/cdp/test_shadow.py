"""Check both Playwright clients on open roots, separately from the locked v1 matrix."""

import argparse
import asyncio
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from matrix.run import HERE, VERSION, exercise


def expectations(chromium):
    return {
        "ready": "Ready",
        "declarative": "Weekend board",
        "text": 1,
        "scoped": ["Rapid"],
        "xpath": ["Local"],
        "local_xpath": ["Kyoto", "Osaka"],
        "sibling": ["Rapid"],
        "empty": [],
        "nested": ["Reserve"],
        "closed": 0,
        "host_text": [1, 1, ""],
        "union": ["Weekend board", ["Weekend board", "Remove ticket"]],
        "hidden": [1, 0],
        # The ordinary data attribute policy still applies inside open trees.
        "attribute": "sample" if chromium else None,
        "enumerate": ["First", "Second"],
        "keyboard": ["ko", "k|kx|k|ko|"],
        "fill": [True, "Osaka", True, "Kyoto"],
        "click": ["Pending", "To Osaka"],
        "detach": [1, 0, 0, 1],
        "large_focus": ["L", 1],
    }



def page_digest():
    return hashlib.sha256((HERE / "shadow.html").read_text(encoding="utf8").encode()).hexdigest()


def replay():
    root = HERE.parents[2] / "docs/results"
    saved = root / "launch/playwright"
    verification = root / "launch/verification"
    for path, reference, passed in [
        (saved / "release.json", root / "release-windows/v2.1.1/playwright.json", 4),
        (saved / "before.json", root / "mixed-tabs/playwright.json", 4),
        (saved / "after.json", saved / "playwright.json", 20),
        (saved / "chrome.json", root / "playwright/chromium.json", 20),
        (saved / "consumer.json", saved / "playwright.json", 20),
        (verification / "components.json", verification / "matrix.json", 20),
        (root / "launch/imports/components.json", root / "launch/imports/matrix.json", 20),
        (root / "launch/callbacks/components.json", root / "launch/callbacks/matrix.json", 20),
        (root / "launch/window-ids/components.json", root / "launch/window-ids/matrix.json", 20),
        (root / "launch/background-reads/components.json", root / "launch/background-reads/matrix.json", 20),
    ]:
        name = path.stem if path.parent == saved else path.parent.name
        report = json.loads(path.read_bytes())
        expected = expectations(name == "chrome")
        clients = report["results"]
        if (report["playwright"] != VERSION or report["engine"] != ("chromium" if name == "chrome" else "dashdom")
                or report["binary_sha256"] != json.loads(reference.read_bytes())["binary_sha256"]
                or report["page_sha256"] != page_digest() or set(clients) != {"python", "node"}
                or report["defined"] != len(expected) or report["passed_in_both"] != passed
                or any(row.keys() != expected.keys() or set(row.values()) - {"pass", "client-error", "fail"}
                       for row in clients.values())
                or sum(all(row[key] == "pass" for row in clients.values()) for key in expected) != passed):
            raise ValueError(f"Invalid {name} shadow report")
        print(f"{name} {passed}/{len(expected)} paired")


async def run(binary, chromium):
    if version("playwright") != VERSION:
        raise RuntimeError(f"install playwright=={VERSION}")
    expected = expectations(chromium)
    results = {}
    for client in ("python", "node"):
        try:
            async with asyncio.timeout(75):
                actual = await exercise(binary, client, "shadow", chromium)
            if actual.keys() != expected.keys():
                raise ValueError("incomplete shadow observations")
            # JSON distinguishes a boolean from a numeric count in both clients.
            results[client] = {key: "pass" if json.dumps(actual[key]) == json.dumps(value)
                               else "client-error" if actual[key] == {"error": "client"} else "fail"
                               for key, value in expected.items()}
        except Exception as error:
            # Playwright errors may contain the private WebSocket endpoint.
            print(f"{client} shadow observations failed ({type(error).__name__})", file=sys.stderr)
            return 1
    passed = sum(all(row[key] == "pass" for row in results.values()) for key in expected)
    with binary.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    print(json.dumps({
        "engine": "chromium" if chromium else "dashdom", "playwright": VERSION,
        "binary_sha256": digest, "page_sha256": page_digest(),
        "results": results, "defined": len(expected), "passed_in_both": passed,
    }, indent=2))
    return int(passed != len(expected))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    engine = parser.add_mutually_exclusive_group(required=True)
    engine.add_argument("--dashdom", type=Path)
    engine.add_argument("--chrome", type=Path)
    engine.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.replay:
        sys.exit(replay())
    sys.exit(asyncio.run(run((args.dashdom or args.chrome).resolve(strict=True), bool(args.chrome))))
