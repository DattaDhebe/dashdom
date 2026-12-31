"""Check the installed Rust Book index over loopback. No public-corpus credit."""

import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fixture_http import LoopbackServer


SELECTOR = "html.js.light #mdbook-sidebar a.active, #mdbook-theme-default_theme.theme-selected"
IDLE_MS = 60  # book.js applies the theme color in a timer after the controls are ready.
MIME = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
        ".woff2": "font/woff2", ".png": "image/png", ".svg": "image/svg+xml"}


def installed_book():
    sysroot = subprocess.check_output(["rustc", "--print", "sysroot"], timeout=15,
                                      stderr=subprocess.DEVNULL, encoding="utf-8")
    return Path(sysroot.strip()) / "share/doc/rust/html/book"


class Resources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names = set()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script" and "src" in values:
            self.names.add(values["src"])
        if tag == "link" and {"stylesheet", "icon"}.intersection(values.get("rel", "").split()):
            self.names.add(values["href"])


def snapshot(directory):
    """Read a finite set of original assets once. Requests never become file paths."""
    root = directory.resolve(strict=True)

    def load(name):
        if name != "index.html" and not re.fullmatch(
                r"(?:(?:css|theme|fonts)/)?[\w-][\w.-]*\.(?:js|css|woff2|svg|png)", name, re.ASCII):
            raise ValueError("unexpected asset name")
        path = root / name
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > 2**20:
            raise ValueError("unexpected asset")
        return path.read_bytes()

    index = load("index.html")
    resources = Resources()
    resources.feed(index.decode("utf-8"))
    resources.close()
    fonts = root / "fonts"
    if fonts.resolve() == fonts:
        resources.names.update("fonts/" + path.name for path in fonts.glob("*.woff2"))
    scripts = [name for name in resources.names if name.endswith(".js")]
    for stem in ("toc", "searcher", "book"):
        if not any(re.fullmatch(stem + r"(?:-[a-f0-9]+)?\.js", name) for name in scripts):
            raise ValueError("missing mdBook script")
    if len(resources.names) > 64:
        raise ValueError("too many resources")
    return {"index.html": index, **{name: load(name) for name in sorted(resources.names)}}


@contextmanager
def fixture(files):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            name = self.path.removeprefix("/")
            if name not in files or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                requests.append(None)
                self.send_error(404)
                return
            requests.append(name)
            data = files[name]
            self.send_response(200)
            self.send_header("Content-Type", MIME[Path(name).suffix])
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    class BookServer(LoopbackServer):
        # Chrome may open several simultaneous connections to load scripts and styles.
        request_queue_size = 64

    with BookServer(Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


def matches(elements, origin):
    return [(item.get("tag"), item.get("text"), item.get("href")) for item in elements] == [
        ("a", "The Rust Programming Language", origin + "/title-page.html"), ("button", "Auto", None)]


def native(binary, origin, scripted):
    url = origin + "/index.html"
    options = ["--idle-ms", str(IDLE_MS)] if scripted else ["--no-js"]
    result = subprocess.run([binary, "--allow-private-network", "--allow-origin", origin,
                             "--json-errors", "navigate", url, "--extract", SELECTOR, *options],
                            capture_output=True, timeout=20)
    if result.returncode:
        error = json.loads(result.stderr).get("diagnostic", {}).get("code")
        return "javascript" if error == "javascript" else "navigation"
    page = json.loads(result.stdout)
    if page.get("url") != url:
        return "navigation"
    if not scripted:
        return "pass" if page.get("elements") == [] else "static_match"
    return "pass" if matches(page["elements"], origin) else "mismatch"


def reference(browser, origin, files):
    allowed = {origin + "/" + name for name in files}
    errors = set()

    def intercept(route):
        if route.request.method == "GET" and route.request.url in allowed:
            route.continue_()
        else:
            errors.add("network")
            route.abort()

    def deny_socket(route):
        errors.add("network")
        route.close()

    with browser.new_context(service_workers="block", accept_downloads=False, color_scheme="light") as context:
        context.route("**/*", intercept)
        context.route_web_socket("**/*", deny_socket)
        page = context.new_page()
        page.on("pageerror", lambda _: errors.add("javascript"))
        page.on("requestfailed", lambda _: errors.add("network"))
        page.set_default_timeout(8000)
        url = origin + "/index.html"
        response = page.goto(url, wait_until="load")
        page.wait_for_timeout(IDLE_MS)
        if not response or response.status != 200 or page.url != url:
            return "navigation"
        elements = page.locator(SELECTOR).evaluate_all("""nodes => nodes.map(node =>
            ({tag:node.localName, text:node.textContent.trim(), href:node.href}))""")
    if errors:
        return "network" if "network" in errors else "javascript"
    return "pass" if matches(elements, origin) else "mismatch"


def attempt(files, reader, scripted=True):
    with fixture(files) as (origin, requests):
        try:
            result = reader(origin)
        except Exception:
            # Never copy browser exceptions, local paths or page text into the report.
            result = "adapter"
    required = {"index.html"}
    if scripted:
        required.update(name for name in files if name.endswith(".js"))
    if result == "pass" and (None in requests or not required.issubset(requests)
                             or not scripted and requests != ["index.html"]):
        result = "requests"
    return dict(result=result, scripts=sum(bool(name and name.endswith(".js")) for name in requests))


def identity(path, version):
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return dict(version=version if re.fullmatch(r"(?:dashdom )?\d+(?:\.\d+){1,4}", version) else None,
                sha256=digest)


def run(args):
    files = snapshot(args.book or installed_book())
    binary = args.dashdom.resolve(strict=True)
    version = subprocess.check_output([binary, "--version"], encoding="utf-8",
                                      stderr=subprocess.DEVNULL, timeout=15).strip()
    engines = {"dashdom": identity(binary, version)}
    checks = {"static_control": attempt(files, lambda url: native(binary, url, False), scripted=False),
              "dashdom": attempt(files, lambda url: native(binary, url, True))}
    if args.chrome:
        from playwright.sync_api import sync_playwright
        executable = args.chrome.resolve(strict=True)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=executable, chromium_sandbox=True,
                                    args=["--disable-background-networking", "--no-proxy-server",
                                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]) as browser:
                engines["chrome"] = identity(executable, browser.version)
                checks["chrome"] = attempt(files, lambda url: reference(browser, url, files))
    return dict(mode="rust_book_index", public_corpus_credit=0, idle_ms=IDLE_MS,
                inputs={name: hashlib.sha256(body).hexdigest() for name, body in files.items()},
                engines=engines, checks=checks, passed=all(c["result"] == "pass" for c in checks.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--book", type=Path, help="Trusted Rust Book directory with index.html and assets")
    parser.add_argument("--chrome", type=Path, help="Optional Chrome reference executable (requires Playwright)")
    args = parser.parse_args()
    try:
        report = run(args)
    except Exception as exc:
        parser.error(f"{type(exc).__name__} during setup. Check --book, browser paths and local dependencies.")
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
