"""Check the homepage replay offline (Python 3.11+).

--dashdom PATH checks the two CLI and MCP cases on isolated loopback fixtures.
--chrome PATH adds Playwright checks. Only --capture accesses the public train
page, with network defaults and the verified Windows x64 v2.1.1 release.
"""

import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_routes as routes
from compat import mcp_reads

DOCS = routes.ROOT / "docs"
REPORT = DOCS / "results/launch/train/windows-x64.json"
VERSION = "2.1.1"
ASSET = f"dashdom-{VERSION}-x86_64-pc-windows-msvc.zip"
PATH = "/routes.html?features=bike&features=step-free"
URL = "https://dattadhebe.github.io/dashdom" + PATH
VALUES = {"on": "G24 · 08:15 → 08:45 · Platform 3", "off": "Loading timetable…"}
CHECKS = ("markdown", "extract", "mcp")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identity():
    release = json.loads((DOCS / f"results/v{VERSION}/packages.json").read_bytes())
    require(release["version"] == VERSION, "release mismatch")
    return dict(version=VERSION, commit=release["commit"], target="win32-x64",
                asset=ASSET, archive_sha256=release["assets"][ASSET],
                executable_sha256=release["executables"]["win32-x64"],
                fixture_sha256_lf={name: sha256((DOCS / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                                   for name in ("routes.html", "routes.js")})


def command(mode, check="markdown"):
    output = "--markdown" if check == "markdown" else '--extract "#result"'
    return f'dashdom navigate "{URL}" {output}' + (" --no-js" if mode == "off" else "")


def verify(mode, row):
    value = VALUES[mode]
    require(row["extract"] == [{"tag": "output", "text": value}], f"{mode}: CLI #result mismatch")
    require(row["mcp"]["texts"] == [value], f"{mode}: MCP #result mismatch")
    for md in (row["markdown"], row["mcp"]["markdown"]):
        require(md.count("## Results\n") == 1
                and f"\n## Results\n\n- {value}\n\n## Controls" in md
                and all(text not in md for text in VALUES.values() if text != value),
                f"{mode}: incorrect agent-visible Markdown")


@contextmanager
def serve(handler):
    with routes.LoopbackServer(handler) as server:
        server.requests = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


async def mcp(args, url, scripted):
    process = await asyncio.create_subprocess_exec(
        *args, "mcp", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=2_000_000)
    worker = mcp_reads.Worker(process, [])
    try:
        version = await asyncio.wait_for(worker.handshake(), 15)
        page = await mcp_reads.call(worker, "dashdom_navigate", url=url, javascript=scripted,
                                    view="markdown", timeout_ms=10000)
        if page is None:
            raise ConnectionError
        dom = await mcp_reads.call(worker, "dashdom_extract", selector="#result", text_only=True, limit=2)
        require(dom is not None and dom["url"] == url, "MCP extraction failed")
        return dict(version=version, markdown=page["markdown"], texts=dom["texts"])
    finally:
        require(await worker.close(), "MCP process did not exit cleanly")


def read(binary, mode, check, origin=None):
    scripted = mode == "on"
    url = origin + PATH if origin else URL
    args = [str(binary)]
    if origin:
        args.extend(["--allow-private-network", "--allow-origin", origin])
    if check == "mcp":
        return asyncio.run(mcp(args, url, scripted))
    options = ["--markdown"] if check == "markdown" else ["--extract", "#result"]
    result = subprocess.run([*args, "navigate", url, *options, *([] if scripted else ["--no-js"])],
                            timeout=30, capture_output=True, check=True)
    if check == "markdown":
        return result.stdout.decode("utf-8")
    data = json.loads(result.stdout)
    require(data["url"] == url, "unexpected extracted URL")
    return data["elements"]


def loopback(binary):
    baseline = {}
    with serve(routes.Fixture) as (server, origin):
        for mode in VALUES:
            row = {check: read(binary, mode, check, origin) for check in CHECKS}
            requests = [PATH, "/routes.js"] if mode == "on" else [PATH]
            require(server.requests == requests * len(CHECKS), "unexpected fixture requests")
            server.requests.clear()
            verify(mode, row)
            baseline[mode] = row
    return baseline


def capture(binary, archive, output):
    build = identity()
    require(sys.platform == "win32" and platform.machine().lower() in ("x86_64", "amd64")
            and sha256(archive.read_bytes()).hexdigest() == build["archive_sha256"]
            and sha256(binary.read_bytes()).hexdigest() == build["executable_sha256"]
            and subprocess.check_output([str(binary), "--version"], timeout=10).decode().strip()
            == f"dashdom {VERSION}", "expected released Windows x64 executable and archive")
    require(not output.exists(), "give a new capture path")
    baseline = loopback(binary)
    report = dict(build=build, host=platform.platform(), captured_at=mcp_reads.now(),
                  url=URL, selector="#result", protocol=mcp_reads.PROTOCOL, runs={})
    for mode in VALUES:
        row = dict(command=command(mode), extract_command=command(mode, "extract"), attempts={})
        for check in CHECKS:
            attempts = row["attempts"][check] = []
            for attempt in range(3):
                time.sleep(1.1)
                try:
                    actual = read(binary, mode, check)
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ConnectionError, TimeoutError) as exc:
                    attempts.append(type(exc).__name__)
                    print(mode, check, attempts[-1], flush=True)
                    if attempt == 2:
                        raise
                else:
                    # Never persist arbitrary network responses or exception details.
                    require(actual == baseline[mode][check], f"{check}: public and local output differed")
                    row[check] = actual
                    attempts.append("pass")
                    break
        verify(mode, row)
        report["runs"][mode] = row
    output.parent.mkdir(exist_ok=True, parents=True)
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(f"Verified public CLI/MCP output in {output}")


def check_replay():
    report = json.loads(REPORT.read_bytes())
    source = (DOCS / "index.html").read_text(encoding="utf-8")
    date = datetime.fromisoformat(report["captured_at"]).date().isoformat()
    require(report["build"] == identity() and report["url"] == URL and report["selector"] == "#result"
            and report["protocol"] == mcp_reads.PROTOCOL and report["runs"].keys() == VALUES.keys(),
            "replay identity or fixtures changed")
    require(f'<time datetime="{date}">{date}</time> UTC' in source
            and f"DashDOM v{VERSION} · Windows x64" in source, "unlabelled or outdated replay")
    for mode, row in report["runs"].items():
        verify(mode, row)
        require(row["mcp"]["version"] == VERSION and row["command"] == command(mode)
                and row["extract_command"] == command(mode, "extract")
                and all(row["attempts"][key][-1] == "pass" for key in CHECKS),
                "capture command or outcome mismatch")
        card = source.split(f'id="command-{mode}"', 1)[1].split("</section>", 1)[0]
        code = card.split(">", 1)[1].split("</code>", 1)[0]
        excerpt = card.split('<pre lang="en">', 1)[1].split("</pre>", 1)[0]
        require(unescape(re.sub(r"<[^>]*>", "", code)) == command(mode)
                and re.sub(r"<[^>]*>", "", excerpt) == "## Results\n\n- " + VALUES[mode],
                f"{mode}: wrong command or recorded output")
    links = {unescape(link) for link in re.findall(r'<a [^>]*href="([^"]+)"', source)}
    require({"./install.html", "./agents.html", "./compatibility.html", "#challenge", "./race.html",
             "./challenges.html", "./results/launch/train/windows-x64.json", "." + PATH,
             "https://github.com/DattaDhebe/dashdom"} <= links, "missing homepage link")
    for link in links:
        if link.startswith("#"):
            require(f'id="{link[1:]}"' in source, "bad fragment")
        elif link.startswith("./"):
            require((DOCS / urlsplit(link).path).is_file(), "bad link " + link)
        else:
            require(link.startswith("https://github.com/"), "unexpected external destination")


def check_challenges(page, lang):
    page.locator('#options button', has_text="h2").press("Enter")
    require(page.locator("#matches li").count() == 2, "unexpected selector result")
    page.locator("#next").press("Enter")
    require(page.locator("#question:focus").count() == 1, "second challenge lost focus")
    page.get_by_role("button", name="1", exact=True).press("Space")
    require(page.locator("#matches li").count() == 1, "limit ignored")
    with page.expect_download() as pending:
        page.locator("#save").press("Enter")
    require(pending.value.path().read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "bad challenge card")
    page.locator("#challenges").click()
    require(page.locator("html").get_attribute("lang") == lang, "challenge locale lost")
    solutions = [
        dict(selector="#trips a[data-open=yes] b", limit=2, text_only=True),
        dict(target=dict(role="textbox", name="Departure city"), value="東京", view="summary"),
        [dict(name="dashdom_wait", arguments=dict(selector="#results a")),
         dict(name="dashdom_extract", arguments=dict(selector="#results a[data-channel=stable][data-supported=true]"))],
    ]
    for i, answer in enumerate(solutions):
        page.locator("#steps button").nth(i).click()
        page.locator("#answer").fill(json.dumps(answer, ensure_ascii=False))
        if i == 2:
            page.locator("#pick").select_option("number")
        page.locator("#run").press("Enter")
        require(page.locator("#checks .pass").count() == 3, f"developer challenge {i} failed")


def check_race(page, root):
    # Replay the canonical URL for every shareable metric and group.
    for metric in ("accuracy", "median", "p95"):
        for task in ("block", "documents", "extraction", "dynamic", "forms", "navigation"):
            if metric == "accuracy" and task != "block":
                continue
            params = ([] if metric == "median" else ["metric=" + metric]) + ([] if task == "block" else ["task=" + task])
            url = root + "race.html" + ("?" + "&".join(params) if params else "")
            page.goto(url)
            require(page.locator('[data-metric][aria-pressed=true]').get_attribute("data-metric") == metric
                    and page.locator("#scope").input_value() == task, "race link lost its selection")
            page.locator("#share").press("Enter")
            require(page.evaluate("window.copied") == url, "race share mismatch")
    # Older snapshots render the current race immediately. Newer ones
    # also offer a chaptered film and a shareable #video link.
    choices = page.locator("#filmOptions").count() == 1
    page.locator("#export").click()
    if choices:
        require(page.locator("#allMetrics").is_visible(), "missing film export")
        page.locator("#oneMetric").press("Enter")
    check_download(page, "navigation-p95" if choices else None)
    if choices:
        page.goto(root + "race.html#video")
        check_download(page, "Median-P95-Accuracy")
        require(page.locator("#chapters button:visible").count() == 3, "missing video chapters")


def check_download(page, expected_name):
    with page.expect_download(timeout=120000) as pending:
        page.locator("#save").click(timeout=110000)
    name = pending.value.suggested_filename
    film = pending.value.path().read_bytes()
    require(not expected_name or expected_name in name, "wrong race video selection")
    require(len(film) > 1024 and (film[4:8] == b"ftyp" or film.startswith(b"\x1aE\xdf\xa3")),
            "expected nonempty MP4 or WebM download")
    print(f"Race share links and video verified ({name}, {len(film)} bytes)")


def browser_checks(executable):
    from playwright.sync_api import sync_playwright

    # Intercept all requests. Read only these local pages and leave the OS clipboard alone.
    root = "https://dattadhebe.github.io/dashdom/"
    pages = {root + name: DOCS / name for name in ("index.html", "race.html", "challenges.html")}
    pages[root] = DOCS / "index.html"
    errors = []

    def dispatch(route):
        file = pages.get(route.request.url.split("?", 1)[0])
        if file and route.request.method == "GET":
            route.fulfill(path=file, content_type="text/html; charset=utf-8")
        else:
            errors.append("unexpected request")
            route.abort()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(executable))
        page = browser.new_page(service_workers="block", reduced_motion="reduce")
        page.set_default_timeout(7000)
        page.route("**/*", dispatch)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
            configurable: true, value: {writeText: async text => {window.copied = text}}
        })""")
        for lang, width in (("en", 1280), ("es", 320)):
            page.set_viewport_size({"width": width, "height": 800})
            page.emulate_media(color_scheme="dark" if lang == "es" else "light")
            page.goto(root + ("?lang=es" if lang == "es" else ""))
            require(page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    and page.locator("header nav a:visible").count() == 4, "bad header or viewport overflow")
            cards = [node.bounding_box() for node in page.locator(".run").all()]
            require((cards[0]["y"] == cards[1]["y"]) == (width > 768), "wrong card layout")
            for mode in ("off", "on"):
                for _ in range(12):
                    page.keyboard.press("Tab")
                    if page.locator("#copy-" + mode + ":focus-visible").count():
                        break
                else:
                    raise ValueError("copy command inaccessible by keyboard")
                page.keyboard.press("Enter")
                require(page.evaluate("window.copied") == command(mode), "clipboard mismatch")
            page.evaluate("delete navigator.clipboard; Object.defineProperty(navigator,'clipboard',{value:null})")
            page.locator("#copy-off").click()
            require(page.evaluate("getSelection().toString()") == command("off"), "manual copy unavailable")
            page.locator('a[href="#challenge"]').press("Enter")
            for _ in range(2):
                page.locator("#language").press("Space")
            require(page.url.endswith("#challenge") and page.locator("html").get_attribute("lang") == lang,
                    "language toggle lost the shared link")
            check_challenges(page, lang)
        page.set_viewport_size({"width": 1280, "height": 900})
        check_race(page, root)
        require(not errors, repr(errors))
        print(f"Chrome {browser.version} verified keyboard, copy, fallback, mobile and both languages")
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path)
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--capture", type=Path, help="record public results in a new file")
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.capture:
        if not args.dashdom or not args.archive:
            parser.error("--capture requires --dashdom and --archive")
        capture(args.dashdom.resolve(), args.archive, args.capture)
        return
    if args.archive:
        parser.error("--archive is only used for a fresh --capture")
    check_replay()
    print("Homepage replay, release hashes and links verified offline")
    if args.dashdom:
        loopback(args.dashdom.resolve())
        print("CLI and MCP results verified on loopback")
    if args.chrome:
        browser_checks(args.chrome.resolve())


if __name__ == "__main__":
    main()
