"""Compare media alternatives on loopback without a playable resource.

python -B scripts/check_media_fallback.py BINARY [--chrome PATH] [--all-browsers] [--output NEW.json]
python -B scripts/check_media_fallback.py --verify BEFORE.json AFTER.json [--all-browsers]
"""

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_date_reads import EXTRA, INDEX, SELECTOR, native, observe
from check_scheduled_callbacks import digest, launch
from compat.mdbook import fixture


# Each page publishes the same station announcement through a different path.
# The data URL contains plain text. A <source> child can leave play() pending
# when every source is unsupported, so assign the typed URL directly.
# Construct the elements in script. On a scripts-disabled page WebKit builds
# native controls for a parser-inserted video using its own blob URLs.
SCRIPTS = {
    "text": "announce();",
    "format": """
    const audio = document.createElement("audio");
    if (audio.canPlayType("audio/x-dashdom-unsupported") === "") announce();
    else finish("Playable");
""",
    "play": """
    const video = document.createElement("video");
    video.muted = true;
    video.preload = "none";
    video.src = "data:video/x-dashdom-unsupported,unavailable";
    const pending = video.play();
    if (!(pending instanceof Promise)) throw Error();
    pending.then(() => finish("Playing"), error => {
        if (error instanceof DOMException &&
            (error.name === "NotAllowedError" || error.name === "NotSupportedError")) announce();
        else finish("Unexpected rejection");
    });
""",
}
EXPECTED = {name: {"static": ["Wait"], "scripted": ["G24 now leaves from platform 7"]} for name in SCRIPTS}


def page(name):
    return ("""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<output>Wait</output><script>
const output = document.querySelector("output");
function finish(text) {
    output.textContent = text;
    output.id = "done";
}
function announce() {
    finish(["G24", "now leaves from platform", 7].join(" "));
}
try {
""" + SCRIPTS[name] + """
} catch { finish("Unavailable"); }
</script>""").encode()


PAGES = {name: page(name) for name in SCRIPTS}


def reference(browser, origin, steps, row):
    url = origin + "/" + INDEX
    row["version"] = browser.version
    errors = []

    def intercept(route):
        if route.request.method == "GET" and route.request.url == url:
            route.continue_()
        else:
            errors.append("network")
            route.abort()

    for phase, expected in steps.items():
        row["phase"] = phase
        with browser.new_context(java_script_enabled=phase == "scripted", service_workers="block",
                                 accept_downloads=False) as context:
            context.route("**/*", intercept)
            tab = context.new_page()
            tab.on("pageerror", lambda _: errors.append("javascript"))
            tab.set_default_timeout(5000)
            response = tab.goto(url)
            if not response or response.status != 200:
                return False
            if phase == "scripted":
                # Rejection may happen after load when the browser checks the data URL.
                tab.locator("output#done").wait_for(state="attached")
            if tab.url != url or not observe(row, tab.locator(SELECTOR).all_text_contents(), expected):
                return False
    return not errors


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
    return dict(mode="media_fallback_loopback", public_corpus_credit=0,
                page_sha256={name: sha256(page).hexdigest() for name, page in PAGES.items()},
                expected_sha256=sha256(json.dumps(EXPECTED, sort_keys=True).encode()).hexdigest(),
                binary_sha256=hashes, checks=checks, passed_tasks=counts, tasks=len(EXPECTED),
                passed=all(count == len(EXPECTED) for count in counts.values()))


def verify(before, after, all_browsers=False):
    """Verify the passing text control and the two repaired alternatives."""
    def require(condition):
        if not condition:
            raise ValueError("invalid media fallback comparison")

    require(before["binary_sha256"]["dashdom"] != after["binary_sha256"]["dashdom"])
    for trial, fixed in ((before, False), (after, True)):
        hashes = trial["binary_sha256"]
        require(set(hashes) == {"dashdom", "chrome"} or (fixed and set(hashes) == {"dashdom"}))
        require(len(set(hashes.values())) == len(hashes))
        require(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes.values()))
        extra = set(trial["checks"]) - set(hashes)
        if extra or all_browsers:
            require(extra == set(EXTRA) and "chrome" in hashes)
        checks = {}
        for engine in (*hashes, *extra):
            version = trial["checks"][engine]["text"]["version"]
            if engine == "dashdom":
                require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version))
            else:
                require(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version))
                if engine in before["checks"]:
                    require(version == before["checks"][engine]["text"]["version"])
            if engine == "chrome":
                require(hashes["chrome"] == before["binary_sha256"]["chrome"])
            checks[engine] = {}
            for name in EXPECTED:
                passed = fixed or engine != "dashdom" or name == "text"
                row = checks[engine][name] = dict(version=version, passed=passed, requests=2,
                                                  observations=2, phase="complete")
                if not passed:
                    row.update(phase="scripted", error="unavailable")
        require(json.dumps(trial, sort_keys=True) == json.dumps(report(hashes, checks), sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--all-browsers", action="store_true",
                        help="Run or require Chrome, Edge, Firefox and WebKit on both builds")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    args = parser.parse_args()
    if args.verify:
        if args.binary or args.chrome or args.output:
            parser.error("offline verification accepts only two reports")
        try:
            verify(*(json.loads(path.read_bytes()) for path in args.verify), all_browsers=args.all_browsers)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            parser.error("invalid media fallback comparison or mismatched inputs")
        print("Verified text control, unsupported format, rejected play promise and identical inputs.")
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
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = digest(chrome)
        from playwright.sync_api import sync_playwright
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
