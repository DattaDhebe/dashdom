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


async def run(binary, chromium):
    if version("playwright") != VERSION:
        raise RuntimeError(f"install playwright=={VERSION}")
    expected = {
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
        "binary_sha256": digest, "page_sha256": hashlib.sha256((HERE / "shadow.html").read_text(encoding="utf8").encode()).hexdigest(),
        "results": results, "defined": len(expected), "passed_in_both": passed,
    }, indent=2))
    return int(passed != len(expected))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    engine = parser.add_mutually_exclusive_group(required=True)
    engine.add_argument("--dashdom", type=Path)
    engine.add_argument("--chrome", type=Path)
    args = parser.parse_args()
    sys.exit(asyncio.run(run((args.dashdom or args.chrome).resolve(strict=True), bool(args.chrome))))
