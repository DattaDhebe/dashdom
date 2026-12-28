"""Check the route exercise with DashDOM and optionally Playwright browsers.

Run with Python 3.11+ from a checkout. The default run only needs DashDOM.
See docs/CLIENTS.md for the optional browser comparison.
"""

import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading
from time import perf_counter_ns
from urllib.parse import urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from mcp_client import Worker

FILES = {"/" + filename: (ROOT / "docs" / filename).read_bytes()
         for filename in ("routes.html", "routes.js", "stops.js")}
KEYS = ("bike", "step-free", "quiet", "power")
TRAINS = {
    "G12": ("07:55", "08:25", 2),
    "G18": ("08:10", "08:40", 1),
    "G24": ("08:15", "08:45", 3),
    "G30": ("08:25", "08:55", 2),
}


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        name = urlsplit(self.path).path
        if name not in FILES:
            return self.send_error(404)
        body = FILES[name]
        self.send_response(200)
        mime = "text/html" if name.endswith(".html") else "text/javascript"
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.server.requests.append("POST " + self.path)
        self.send_error(405)


def names(es):
    if es:
        return "Servicios de la ruta", "Buscar trenes", (
            "Espacio para bicicletas", "Acceso sin escalones", "Coche silencioso", "Toma de corriente")
    return "Route features", "Find trains", (
        "Bike space", "Step-free access", "Quiet carriage", "Power outlet")


def path(es, keys):
    pairs = [("lang", "es")] if es else []
    pairs.extend(("features", key) for key in keys)
    return "/routes.html" + ("?" + urlencode(pairs) if pairs else "")


class Dash:
    def __init__(self, binary):
        self.worker = Worker("dashdom", binary, sys.stderr)
        try:
            info = self.worker.handshake()
            self.version = info["server"]["version"]
        except Exception:
            self.worker.close()
            raise

    def call(self, tool, **args):
        self.worker.deadline = perf_counter_ns() + 10_000_000_000
        result = self.worker.request("tools/call", name="dashdom_" + tool,
                                     arguments={"session_id": "route-check", **args})
        return result["structuredContent"]

    def close(self):
        clean = self.worker.close()
        if not clean:
            raise RuntimeError("DashDOM did not exit cleanly")

    def goto(self, url, es):
        self.box, self.btn, _ = names(es)
        self.call("navigate", url=url, view="summary")

    def choose(self, keys):
        self.call("select", target={"role": "listbox", "name": self.box}, values=keys, view="summary")

    def stops(self, es):
        name = "Ver paradas" if es else "Show stops"
        self.call("click", target={"role": "button", "name": name})
        self.call("wait", selector="#stops", text="River Square")
        return self.call("extract", selector="#stops", text_only=True)["texts"][0]

    def submit(self):
        self.call("click", target={"role": "button", "name": self.btn}, view="summary")

    def traverse(self, direction):
        self.call("go_" + direction)

    def readout(self):
        page = self.call("controls", role="listbox", name=self.box)
        control, = page["controls"]
        assert control["multiple"] and control["option_count"] == 4 and not control["disabled"]
        assert control["selected_count"] == len(control["selected_indices"])
        texts = self.call("extract", selector="#picked, #result", text_only=True)
        assert texts["url"] == page["url"]
        return (page["url"], control["selected_indices"], *texts["texts"])


class Desktop:
    def __init__(self, browser, base):
        self.page = browser.new_page(service_workers="block", reduced_motion="reduce")
        self.page.set_default_timeout(8000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

        def local_only(route):
            if route.request.url.startswith(base + "/") and route.request.method == "GET":
                route.continue_()
            else:
                self.errors.append(route.request.url)
                route.abort()

        self.page.route("**/*", local_only)

    def close(self):
        self.page.context.close()

    def goto(self, url, es):
        box, btn, _ = names(es)
        self.page.goto(url)
        self.box = self.page.get_by_role("listbox", name=box, exact=True)
        self.btn = self.page.get_by_role("button", name=btn, exact=True)
        self.page.locator("#features:enabled").wait_for()
        assert self.box.is_enabled() and self.btn.is_enabled()

    def choose(self, keys):
        self.box.select_option(list(keys))

    def stops(self, es):
        name = "Ver paradas" if es else "Show stops"
        self.page.get_by_role("button", name=name, exact=True).click()
        self.page.locator("#stops").filter(has_text="River Square").wait_for()
        return self.page.locator("#stops").text_content()

    def submit(self):
        self.btn.click()

    def traverse(self, direction):
        getattr(self.page, "go_" + direction)()

    def readout(self):
        assert not self.errors, self.errors
        data = self.page.evaluate("""() => [
            location.href,
            Array.from(document.querySelector('#features').selectedOptions, opt=>opt.index),
            document.querySelector('#picked').textContent, document.querySelector('#result').textContent
        ]""")
        return tuple(data)


def exercise(agent, base, es, log):
    _, _, labels = names(es)
    checks = {}
    requests = []

    def check(step, keys, train, draft=None):
        saved = [key for key in KEYS if key in keys]
        shown = saved if draft is None else draft
        indices = [i for i, key in enumerate(KEYS) if key in shown]
        picked = " + ".join(labels[index] for index in indices) or (
            "Ningún servicio seleccionado." if es else "No features selected.")
        if draft is not None:
            message = "Todo listo para buscar." if es else "Ready to search."
        elif train is None:
            message = "Aún no hay búsquedas." if es else "No search yet."
        elif train == "-":
            message = "Ningún tren ofrece todos los servicios seleccionados." if es else "No train offers all selected features."
        else:
            dep, arr, platform = TRAINS[train]
            stop = "Andén" if es else "Platform"
            message = f"{train} · {dep} → {arr} · {stop} {platform}"
        expected = (base + path(es, saved), indices, picked, message)
        observed = agent.readout()
        assert observed == expected, (step, observed, expected)
        assert log == requests, (step, log, requests)
        checks[step] = observed

    def navigate(step, keys, train):
        destination = path(es, keys)
        requests.extend([destination, "/routes.js"])
        agent.goto(base + destination, es)
        check(step, keys, train)

    def search(step, current, target, train):
        agent.choose(target)
        check(step + "-draft", current, None, target)
        agent.submit()
        check(step, target, train)

    def move(step, direction, keys, train):
        agent.traverse(direction)
        check(step, keys, train)

    log.clear()
    a, b = ("step-free", "bike"), ("quiet", "step-free")
    missing, power = ("power", "quiet"), ("power",)
    navigate("initial", (), None)
    search("both", (), a, "G24")
    agent.submit()
    check("same-search", a, "G24")
    requests.append("/stops.js")
    for step in ("lazy-stops", "cached-stops"):
        assert agent.stops(es) == "North Station → River Square → Harbor Pier"
        check(step, a, "G24")
    search("changed", a, b, "G18")
    search("no-match", b, missing, "-")
    move("back-1", "back", b, "G18")
    move("back-2", "back", a, "G24")
    move("back-3", "back", (), None)
    move("forward-1", "forward", a, "G24")
    move("forward-2", "forward", b, "G18")
    move("forward-3", "forward", missing, "-")
    move("back-before-branch", "back", b, "G18")
    search("branch", b, power, "G30")
    move("branch-back", "back", b, "G18")
    move("branch-forward", "forward", power, "G30")
    navigate("direct", ("bike", "step-free"), "G24")
    search("direct-changed", a, ("quiet", "bike"), "G12")
    move("direct-back", "back", a, "G24")
    move("direct-forward", "forward", ("quiet", "bike"), "G12")
    navigate("normalized-direct", ("power", "unknown", "bike", "power"), "G30")
    search("direct-no-match", ("bike", "power"), missing, "-")
    move("normalized-back", "back", ("bike", "power"), "G30")
    move("normalized-forward", "forward", missing, "-")
    return checks, requests


def run(client, base, log, name, es):
    with closing(client):
        observations, requests = exercise(client, base, es, log)
    print(name, "es" if es else "en", len(observations), "checkpoints,", len(requests), "GETs")
    return observations


def compare(args, base, log):
    results = {}
    for es in (False, True):
        client = Dash(args.dashdom.resolve(strict=True))
        results[es] = run(client, base, log, "DashDOM " + client.version, es)
    if not args.browser:
        return

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        for name in args.browser:
            if name == "firefox":
                browser = pw.firefox.launch()
            else:
                channel = "msedge" if name == "edge" else "chrome"
                options = ({"executable_path": args.chrome.resolve(strict=True)}
                           if name == "chrome" and args.chrome else {"channel": channel})
                browser = pw.chromium.launch(chromium_sandbox=True, **options)
            with closing(browser):
                for es in (False, True):
                    observed = run(Desktop(browser, base), base, log, name + " " + browser.version, es)
                    assert observed == results[es], (name, es)


def main():
    if not __debug__:
        raise SystemExit("Run without -O so verification assertions are active")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True, help="Path to the DashDOM executable")
    parser.add_argument("--browser", action="append", choices=("chrome", "edge", "firefox"),
                        help="Optional reference browser. Repeat to compare multiple browsers.")
    parser.add_argument("--chrome", type=Path, help="Override the Chrome executable for --browser chrome")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        server.requests = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            compare(args, f"http://127.0.0.1:{server.server_port}", server.requests)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
