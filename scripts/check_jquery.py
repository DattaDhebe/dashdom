"""Exercise pinned jQuery distributions on loopback with DashDOM and optional Chrome.

Run npm pack --ignore-scripts jquery@3.7.1 jquery@4.0.0 in an archive directory.
Then run python -B scripts/check_jquery.py BINARY DIRECTORY [--chrome EXECUTABLE].
The driver never downloads dependencies or stores browser error messages.
"""

import argparse
import asyncio
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from compat.mcp_reads import call
from compat.mdbook import fixture
from compat.soak import Worker


ARCHIVES = {
    "3.7.1": "68a9f787516da47c680e09c187bcbac4536b6f85d90eb882844e12919e583f53",
    "4.0.0": "7ac123e4992439dc6a966cb4444fceb7f4698db94904a1256df542d5deb80f59",
}
INDEX = "trips/index.html"
SCRIPT = "jquery.min.js"
SELECTOR = "output, button"
BUTTON = "Show route"
PAGE = b"""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<main><ol><li>Harbour</li><li>Park</li><li>Pier</li></ol><output>Waiting</output></main>
<script src="/jquery.min.js"></script>
<script>
(function ($) {
    const board = $("main"), status = $("output"), list = $("ol")[0];
    const [start, finish, stop] = $("li").get();
    list.insertBefore(stop, finish);
    // Merge overlapping selections in reverse order after changing the tree.
    const stops = $(finish).add("li:first-child, li:nth-child(2)").add(stop).get();
    if (stops.length !== 3 || stops[0] !== start || stops[1] !== stop || stops[2] !== finish)
        return status.text("Order mismatch");
    const [card] = $.parseHTML('<section><a href="map">Map</a><button type="button">Show route</button></section>');
    const link = $(card).find("a")[0], button = $(card).find("button")[0];
    const map = location.origin + "/trips/map";
    if (card.ownerDocument === document || card.ownerDocument.defaultView !== null ||
        link.ownerDocument !== card.ownerDocument || card.isConnected || link.href !== map)
        return status.text("Detached mismatch");
    board.on("click", "button", function () {
        if (this === button)
            status.text(stops.map(node => $(node).text()).join(" to ") + " " + link.pathname);
    });
    board.append(card);
    if (board.find("button")[0] !== button || link.ownerDocument !== document ||
        !card.isConnected || link.href !== map)
        return status.text("Adoption mismatch");
    status.text("Ready");
})(window.jQuery);
</script>"""
EXPECTED = [["Waiting"], ["Ready", BUTTON], ["Harbour to Pier to Park /trips/map", BUTTON]]


def resources(directory, version):
    data = (directory / f"jquery-{version}.tgz").read_bytes()
    if sha256(data).hexdigest() != ARCHIVES[version]:
        raise ValueError(f"Unexpected jQuery {version} archive")
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        return {INDEX: PAGE, SCRIPT: archive.extractfile("package/dist/" + SCRIPT).read()}


async def native(binary, origin, result):
    proc = await asyncio.create_subprocess_exec(
        binary, "--allow-private-network", "--allow-origin", origin, "mcp",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    worker = Worker(proc, [])
    url = origin + "/" + INDEX
    try:
        result["version"] = await asyncio.wait_for(worker.handshake(), 30)
        for phase, expected in zip(("static", "scripted", "click"), EXPECTED, strict=True):
            result["phase"] = phase
            if phase == "click":
                page = await call(worker, "dashdom_click", target={"role": "button", "name": BUTTON})
            else:
                page = await call(worker, "dashdom_navigate", url=url, javascript=phase == "scripted")
            if not page or page["url"] != url:
                return False
            output = await call(worker, "dashdom_extract", selector=SELECTOR, text_only=True)
            if not output or output["texts"] != expected:
                return False
        return True
    finally:
        if not await worker.close():
            raise RuntimeError("MCP shutdown failed")


def reference(browser, origin, result):
    result["version"] = browser.version
    url = origin + "/" + INDEX
    errors = []

    def intercept(route):
        if route.request.method == "GET" and route.request.url in (url, origin + "/" + SCRIPT):
            route.continue_()
        else:
            errors.append("network")
            route.abort()

    for scripted in (False, True):
        result["phase"] = "scripted" if scripted else "static"
        with browser.new_context(java_script_enabled=scripted, service_workers="block") as context:
            context.route("**/*", intercept)
            page = context.new_page()
            page.on("pageerror", lambda _: errors.append("javascript"))
            page.set_default_timeout(5000)
            page.goto(url)
            values = page.locator(SELECTOR)
            if page.url != url or values.all_text_contents() != EXPECTED[int(scripted)]:
                return False
            if scripted:
                result["phase"] = "click"
                page.get_by_role("button", name=BUTTON, exact=True).click()
                if page.url != url or values.all_text_contents() != EXPECTED[2]:
                    return False
    return not errors


def check(files, reader):
    result = dict(phase="startup", passed=False)
    with fixture(files) as (origin, requests):
        try:
            if reader(origin, result):
                result["phase"] = "requests"
                if requests == [INDEX, INDEX, SCRIPT]:
                    result.update(phase="complete", passed=True)
        except Exception as error:
            result["error"] = type(error).__name__
    result["requests"] = len(requests)
    return result


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("archives", type=Path)
    parser.add_argument("--chrome", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    inputs = {v: resources(args.archives, v) for v in ARCHIVES}
    hashes = {"dashdom": digest(binary)}
    results = {v: dict(dashdom=check(files, lambda *a: asyncio.run(native(binary, *a))))
               for v, files in inputs.items()}
    if digest(binary) != hashes["dashdom"]:
        raise ValueError("DashDOM binary changed during the test")
    if args.chrome:
        from playwright.sync_api import sync_playwright
        chrome = args.chrome.resolve(strict=True)
        hashes["chrome"] = digest(chrome)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=chrome, chromium_sandbox=True, timeout=15000,
                                    args=["--disable-background-networking", "--no-proxy-server",
                                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]) as browser:
                for version, files in inputs.items():
                    results[version]["chrome"] = check(files, lambda *a: reference(browser, *a))
    passed = all(row["passed"] for versions in results.values() for row in versions.values())
    print(json.dumps(dict(mode="jquery_loopback", public_corpus_credit=0, page_sha256=sha256(PAGE).hexdigest(),
                          archives_sha256=ARCHIVES, binary_sha256=hashes, checks=results, passed=passed), indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
