"""Check live collapsed ranges after 35 local DOM edits.

python -B scripts/check_range_edits.py BINARY [--chrome PATH --all-browsers] [--output NEW.json]
python -B scripts/check_range_edits.py --verify REPORT.json [--all-browsers] [--binary PATH]
"""

import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_date_reads import EXTRA
from check_scheduled_callbacks import digest, launch
from compat.mcp_reads import call
from compat.mdbook import fixture
from compat.soak import Worker


# Insertion that leaves the DOM order unchanged can still move endpoints.
# Each operation runs on a new page with all 16 boundary points already live.
EDITS = {
    "insert-first": "root.insertBefore(b,a)",
    "append-first": "root.append(a)",
    "prepend-last": "root.prepend(b)",
    "replace-first": "root.replaceChild(b,a)",
    "reverse": "root.replaceChildren(b,a)",
    "keep-first": "root.replaceChildren(a)",
    "repeat-node": "root.replaceChildren(b,b,a)",
    "afterbegin": 'root.insertAdjacentHTML("afterbegin","<u>0</u>")',
    "beforebegin": 'b.insertAdjacentHTML("beforebegin","<u>0</u>")',
    "afterend": 'a.insertAdjacentHTML("afterend","<u>0</u>")',
    "beforeend": 'root.insertAdjacentHTML("beforeend","<u>0</u>")',
    "text-content": 'root.textContent="321"',
    "root-html": 'root.innerHTML="<i>1</i>"',
    "inner-html": 'a.innerHTML="<b>1</b>"',
    "remove": "a.remove()",
    "node-value": 'tx.nodeValue="345"',
    "replace-data": 'tx.replaceData(1,1,"yyy")',
    "split-inside": "tx.splitText(1)",
    "split-start": "tx.splitText(0)",
    "split-end": "tx.splitText(3)",
    "before-next": "root.insertBefore(a,b)",
    "append-last": "root.append(b)",
    "prepend-first": "root.prepend(a)",
    "before-self": "root.insertBefore(a,a)",
    "replace-self": "root.replaceChild(a,a)",
    "before-null": "root.insertBefore(a,null)",
    "before-first": "root.insertBefore(b,root.firstChild)",
    "nest-first": "b.append(a)",
    "nest-last": "a.append(b)",
    "prepend-fragment": "frag.append(a,b);root.prepend(frag)",
    "replace-fragment": "frag.append(a);root.replaceChild(frag,b)",
    "append-fragment": 'frag.append("Z");root.append(frag)',
    "replace-strings": 'root.replaceChildren("X","Y")',
    "adopt": "document.adoptNode(a)",
    "clear": "root.replaceChildren()",
}
NODES = ("root", "a", "b", "tx", "ty", "frag", "splitTail")
POINTS = [[node, offset] for node, size in enumerate((2, 1, 1, 3, 3, 0)) for offset in range(size + 1)]
FIELDS = ("startNode", "startOffset", "endNode", "endOffset", "collapsed")
SETUP = """<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<div id="root"><i>abc</i><b>def</b></div><output>Wait</output><script>
const root = document.querySelector("#root"), a = root.firstChild, b = root.lastChild;
const tx = a.firstChild, ty = b.firstChild, frag = document.createDocumentFragment();
const nodes = [root, a, b, tx, ty, frag];
const ranges = POINTS.map(([index, offset]) => {
    const range = document.createRange();
    range.setStart(nodes[index], offset);
    range.collapse(true);
    if (range.startContainer !== nodes[index] || range.startOffset !== offset ||
        range.endContainer !== nodes[index] || range.endOffset !== offset || !range.collapsed) throw Error();
    return range;
});
"""
RESULT = """
const rows = ranges.map(r => [nodes.indexOf(r.startContainer), r.startOffset,
                              nodes.indexOf(r.endContainer), r.endOffset, Number(r.collapsed)]);
document.querySelector("output").textContent = JSON.stringify(rows);
</script>"""


def page(edit):
    statement = EDITS[edit] + ";"
    if edit.startswith("split-"):
        statement = f"""const splitTail = {statement}
if (!(splitTail instanceof Text) || splitTail !== tx.nextSibling || nodes.includes(splitTail)) throw Error();
nodes.push(splitTail);"""
    return (SETUP.replace("POINTS", json.dumps(POINTS)) + statement + RESULT).encode()


PAGES = {edit + ".html": page(edit) for edit in EDITS}


def fingerprint(value):
    data = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    return sha256(data).hexdigest()


def require(condition):
    if not condition:
        raise ValueError("invalid range edit report")


def validate_points(points):
    require(type(points) is list and len(points) == len(POINTS))
    require(all(type(p) is list and len(p) == len(FIELDS) and all(type(v) is int for v in p) for p in points))
    return points


async def native(binary, origin):
    process = await asyncio.create_subprocess_exec(
        binary, "--allow-private-network", "--allow-origin", origin, "mcp",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    worker = Worker(process, [])
    matrix = {}
    try:
        version = await asyncio.wait_for(worker.handshake(), 30)
        for edit in EDITS:
            url = origin + "/" + edit + ".html"
            result = await call(worker, "dashdom_navigate", url=url, javascript=True)
            if not result or result["url"] != url:
                raise ValueError(f"navigation failed on {edit}")
            result = await call(worker, "dashdom_extract", selector="output", text_only=True)
            if not result or len(result["texts"]) != 1:
                raise ValueError(f"missing range observations on {edit}")
            matrix[edit] = validate_points(json.loads(result["texts"][0]))
    finally:
        if not await worker.close():
            raise RuntimeError("MCP shutdown failed")
    return version, matrix


def reference(browser, origin):
    errors = []
    matrix = {}
    with browser.new_context(service_workers="block", accept_downloads=False) as context:
        def intercept(route):
            if route.request.method == "GET" and route.request.url == url:
                route.continue_()
            else:
                errors.append("network")
                route.abort()

        context.route("**/*", intercept)
        tab = context.new_page()
        tab.on("pageerror", lambda _: errors.append("javascript"))
        tab.set_default_timeout(5000)
        for edit in EDITS:
            url = origin + "/" + edit + ".html"
            response = tab.goto(url)
            if not response or response.status != 200 or tab.url != url or errors:
                raise ValueError(f"reference failed on {edit}")
            matrix[edit] = validate_points(json.loads(tab.locator("output").text_content()))
    require(not errors)
    return browser.version, matrix


def collect(reader):
    with fixture(PAGES) as (origin, trace):
        version, matrix = reader(origin)
    if trace != list(PAGES):
        raise ValueError("unexpected request order or extra network traffic")
    return version, matrix


# Unanimous result from Chrome 159, Edge 159, Firefox 162 and WebKit 27.2.
# Each pair is a node index and its offset. The column order is POINTS above.
# Both endpoints must match, and collapsed must remain true. A node that
# cannot be identified is -1, which must never be accepted as a split tail.
REFERENCE = {
    "insert-first": "00 02 02 10 11 02 02 30 31 32 33 02 02 02 02 50",
    "append-first": "00 00 01 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "prepend-last": "00 02 02 10 11 02 02 30 31 32 33 02 02 02 02 50",
    "replace-first": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "reverse": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "keep-first": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "repeat-node": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "afterbegin": "00 02 03 10 11 20 21 30 31 32 33 40 41 42 43 50",
    "beforebegin": "00 01 03 10 11 20 21 30 31 32 33 40 41 42 43 50",
    "afterend": "00 01 03 10 11 20 21 30 31 32 33 40 41 42 43 50",
    "beforeend": "00 01 02 10 11 20 21 30 31 32 33 40 41 42 43 50",
    "text-content": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "root-html": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "inner-html": "00 01 02 10 10 20 21 10 10 10 10 40 41 42 43 50",
    "remove": "00 00 01 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "node-value": "00 01 02 10 11 20 21 30 30 30 30 40 41 42 43 50",
    "replace-data": "00 01 02 10 11 20 21 30 31 31 35 40 41 42 43 50",
    "split-inside": "00 01 02 10 12 20 21 30 31 61 62 40 41 42 43 50",
    "split-start": "00 01 02 10 12 20 21 30 61 62 63 40 41 42 43 50",
    "split-end": "00 01 02 10 12 20 21 30 31 32 33 40 41 42 43 50",
    "before-next": "00 00 02 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "append-last": "00 01 01 10 11 01 01 30 31 32 33 01 01 01 01 50",
    "prepend-first": "00 00 02 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "before-self": "00 00 02 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "replace-self": "00 00 02 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "before-null": "00 00 01 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "before-first": "00 02 02 10 11 02 02 30 31 32 33 02 02 02 02 50",
    "nest-first": "00 00 01 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "nest-last": "00 01 01 10 11 01 01 30 31 32 33 01 01 01 01 50",
    "prepend-fragment": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "replace-fragment": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "append-fragment": "00 01 02 10 11 20 21 30 31 32 33 40 41 42 43 50",
    "replace-strings": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
    "adopt": "00 00 01 00 00 20 21 00 00 00 00 40 41 42 43 50",
    "clear": "00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 50",
}
REFERENCE_SHA256 = "8e12c6235560375b690a949a7aef0281c28f827a586e99972833c2d2bd6d0cf2"


def expected():
    rows = {name: [[int(n), int(i), int(n), int(i), 1] for n, i in line.split()]
            for name, line in REFERENCE.items()}
    require(list(rows) == list(EDITS) and fingerprint(rows) == REFERENCE_SHA256)
    return rows


def report(hashes, measurements):
    target = expected()
    runs = {}
    matrices = {}
    for name, (version, matrix) in measurements.items():
        require(set(matrix) == set(EDITS))
        failures = {}
        for edit, reference_row in target.items():
            # Validate the shape and numeric types before comparing. JSON
            # booleans and floats compare equal to integers in Python.
            observed = validate_points(matrix[edit])
            pairs = zip(observed, reference_row, strict=True)
            differences = [index for index, (actual, wanted) in enumerate(pairs) if actual != wanted]
            if differences:
                failures[edit] = differences
        key = fingerprint(matrix)
        matrices[key] = matrix  # identical measurements share one raw matrix
        runs[name] = dict(version=version, matrix_sha256=key, requests=len(PAGES),
                          matching_edits=len(EDITS) - len(failures),
                          matching_points=len(EDITS)*len(POINTS) - sum(map(len, failures.values())),
                          mismatched_points=failures)
    return dict(mode="range_edits_loopback", public_corpus_credit=0,
                page_sha256={name: sha256(body).hexdigest() for name, body in PAGES.items()},
                edits=EDITS, nodes=list(NODES), positions=POINTS, fields=list(FIELDS),
                total_points=len(EDITS)*len(POINTS), reference_sha256=REFERENCE_SHA256,
                binary_sha256=hashes, engines=runs, matrices=matrices,
                passed=bool(runs) and all(not row["mismatched_points"] for row in runs.values()))


def verify(data, all_browsers=False, binary=None):
    """Replay every field, including the numeric endpoints and their identity."""
    engines = data["engines"]
    names = set(engines)
    full = {"dashdom", "chrome", *EXTRA}
    require(names == full or (not all_browsers and names in ({"dashdom"}, {"dashdom", "chrome"})))
    hashes = data["binary_sha256"]
    require(set(hashes) == names.intersection({"dashdom", "chrome"}))
    require(len(set(hashes.values())) == len(hashes))
    require(all(re.fullmatch("[0-9a-f]{64}", digest_value) for digest_value in hashes.values()))
    if binary:
        require(hashes["dashdom"] == digest(binary))
    # Regenerate the entire expected report from the pinned consensus. A
    # different matrix cannot pass by updating its digest or matching totals.
    canonical = expected()
    measurements = {}
    for name, run in engines.items():
        pattern = r"[0-9]+\.[0-9]+\.[0-9]+" if name == "dashdom" else r"[0-9]+(?:\.[0-9]+){1,3}"
        require(re.fullmatch(pattern, run["version"]))
        measurements[name] = run["version"], canonical
    require(json.dumps(data, sort_keys=True) == json.dumps(report(hashes, measurements), sort_keys=True))


def render(data):
    # Keep corresponding endpoints on a single line in the published JSON.
    encoded = json.dumps(data, indent=2)
    compact = re.sub(r"\[\s*-?\d+(?:,\s*-?\d+){4}\s*\]", lambda m: "".join(m[0].split()), encoded)
    return compact + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", nargs="?", type=Path)
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--all-browsers", action="store_true", help="run or require all four references")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--binary", type=Path, help="check the local DashDOM executable against an archived report")
    args = parser.parse_args()
    if args.verify:
        if args.candidate or args.chrome or args.output:
            parser.error("offline verification accepts a report, --all-browsers and --binary")
        try:
            data = json.loads(args.verify.read_bytes())
            verify(data, args.all_browsers, args.binary)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            parser.error("invalid range edit report or changed inputs")
        print(f"Verified all {data['total_points']} collapsed ranges after {len(EDITS)} edits "
              f"in {len(data['engines'])} engines.")
        return 0
    if args.all_browsers and not args.chrome:
        parser.error("--all-browsers requires --chrome PATH for a fresh trial")
    if args.binary or not args.candidate or (args.output and args.output.exists()):
        parser.error("provide a DashDOM binary and choose a new report path")
    binary = args.candidate.resolve(strict=True)
    hashes = {"dashdom": digest(binary)}
    measurements = {"dashdom": collect(lambda origin: asyncio.run(native(binary, origin)))}
    if digest(binary) != hashes["dashdom"]:
        parser.error("DashDOM binary changed")
    if args.chrome:
        from playwright.sync_api import sync_playwright
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = digest(chrome)
        with sync_playwright() as pw:
            for name in (("chrome", *EXTRA) if args.all_browsers else ("chrome",)):
                with launch(pw, name, chrome if name == "chrome" else None) as browser:
                    measurements[name] = collect(lambda origin: reference(browser, origin))
        if digest(chrome) != hashes["chrome"]:
            parser.error("Chrome binary changed")
    data = report(hashes, measurements)
    if data["passed"]:
        verify(data, args.all_browsers, binary)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(render(data))
    for name, run in data["engines"].items():
        print(f"{name} {run['version']} matched {run['matching_points']}/{data['total_points']} range positions "
              f"and {run['matching_edits']}/{len(EDITS)} complete edits")
        if run["mismatched_points"]:
            print("Mismatched position indices", run["mismatched_points"])
    return 0 if data["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
