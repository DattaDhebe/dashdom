"""Broker anonymous GETs for a fresh networkless Playwright reference worker."""

import base64
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect
import roster as r
from run import Reference


# Static script servers can supply a filename even for inline responses.
# Admit a single conservative ASCII basename, never a path or a second
# parameter. The browser must still see the original disposition.
INLINE_SCRIPT = re.compile(
    r'inline(?:[ \t]*;[ \t]*filename[ \t]*=[ \t]*(?P<quote>"?)[a-z0-9][a-z0-9._-]{0,127}(?P=quote))?',
    re.ASCII | re.IGNORECASE,
)


def request(host, address, path, language, *, script=False):
    # Like collect.get, pin a previously validated address and never follow
    # redirects. Also preserve enforcement headers when fulfilling a route.
    connection = HTTPSConnection(host, timeout=10)
    connection._create_connection = lambda *a, **kw: socket.create_connection((address, 443), timeout=10)
    try:
        connection.request("GET", path, headers={
            "User-Agent": collect.AGENT, "Accept-Language": language, "Accept-Encoding": "identity",
        })
        response = connection.getresponse()
        headers = response.headers
        encodings = headers.get_all("Content-Encoding", [])
        r.require(response.status == 200 and (not encodings or
                  (len(encodings) == 1 and encodings[0].lower() == "identity")), "Unsupported response")
        safe = {}
        for name in ("content-type", "content-disposition", "content-security-policy", "x-content-type-options",
                     "permissions-policy", "cross-origin-embedder-policy", "cross-origin-opener-policy",
                     "cross-origin-resource-policy", "referrer-policy"):
            values = headers.get_all(name, [])
            r.require(len(values) <= 1, "Ambiguous headers")
            if values:
                safe[name] = values[0]
        r.require("content-type" in safe, "Missing response type")
        if "content-disposition" in safe:
            mime = safe["content-type"].partition(";")[0].strip().lower()
            r.require(script and mime in ("text/javascript", "application/javascript",
                                          "text/ecmascript", "application/ecmascript")
                      and INLINE_SCRIPT.fullmatch(safe["content-disposition"].strip(" \t")),
                      "Unsupported disposition")
        body = response.read(collect.HTML_LIMIT + 1)
        r.require(len(body) <= collect.HTML_LIMIT, "Oversize response")
        return {"headers": safe, "body": base64.b64encode(body).decode("ascii")}
    finally:
        connection.close()


def request_limit(row):
    if "button" not in row:
        return 8
    r.require(r.number(row["documents"], 3) == 1, "Interaction requires one document")
    return r.number(row["subrequests"], 8)


class RequestPolicy:
    """Apply the same read rules to a supplied robots response and a serial loader."""

    def __init__(self, row, code, mime, body, *, limit=None):
        from collect_roster import wire_url
        maximum = request_limit(row)
        self.limit = maximum if limit is None else r.number(limit, maximum)
        self.action = "button" in row
        self.sealed = False
        self.host, self.language = row["id"], row["language"]
        if code in (404, 410):
            self.rules = b""
        elif code == 200 and mime.split(";")[0] == "text/plain":
            self.rules = body
        else:
            raise collect.Unavailable("robots_unavailable")
        self.count = 0
        self.html = self.read(wire_url(row))
        mime = self.html["headers"]["content-type"].partition(";")[0].strip().lower()
        r.require(mime == "text/html", "Expected HTML")

    def load(self, path, kind):
        raise NotImplementedError

    def read(self, url, *, kind="document"):
        r.require(isinstance(url, str) and url.isascii() and 0 < len(url) <= 4096
                  and url.startswith("https://" + self.host + "/")
                  and not any(ord(ch) <= 32 or ch in "\\#\x7f" for ch in url),
                  "Invalid URL")
        parts = urlsplit(url)
        r.require(parts.netloc == self.host and not parts.path.startswith("//"), "Unexpected authority")
        path = url[len("https://" + self.host):]
        delay = collect.robots_delay(self.rules, path)
        time.sleep(delay)
        return self.load(path, kind)

    def resource(self, item):
        r.fields(item, ["url", "method", "resource"])
        r.require(not self.sealed and item["method"] == "GET"
                  and item["resource"] in ("script", "fetch", "xhr")
                  and self.count < self.limit, "Disallowed resource or budget")
        self.count += 1
        return self.read(item["url"], kind=item["resource"])

    def seal(self):
        r.require(self.action and not self.sealed and self.count == self.limit,
                  "Unexpected activation or incomplete requests")
        self.sealed = True


class Transport(RequestPolicy):
    def __init__(self, row):
        request_limit(row)  # Reject invalid interaction plans before DNS or robots.
        host, language = row["id"], row["language"]
        self.address = collect.resolve(host)
        robots = collect.get(host, self.address, "/robots.txt", language, collect.ROBOTS_LIMIT)
        super().__init__(row, *robots)

    def load(self, path, kind):
        return request(self.host, self.address, path, self.language, script=kind == "script")


def send(pipe, item):
    pipe.write((json.dumps(item, separators=(",", ":")) + "\n").encode())
    pipe.flush()


def receive(pipe, limit=32768):
    data = pipe.readline(limit + 1)
    r.require(len(data) <= limit and data.endswith(b"\n"), "Invalid worker message")
    return json.loads(data, object_pairs_hook=r.unique)


def exchange(proc, version, row):
    r.require(receive(proc.stdout) == {"version": version}, "Wrong reference version")
    if row is None:
        send(proc.stdin, None)
        r.require(proc.wait(timeout=10) == 0, "Reference preflight failed")
        return {"ready": True}
    broker = Transport(row)
    send(proc.stdin, {"row": row, "document": broker.html})
    while True:
        item = receive(proc.stdout)
        if isinstance(item, dict) and set(item) == {"seal"} and item["seal"] is True:
            broker.seal()
            send(proc.stdin, {"sealed": True})
            continue
        if isinstance(item, dict) and set(item) == {"record"}:
            record = item["record"]
            if record["result"] == "observed":
                r.require(record["documents"] == 1 and record["http"] == 200
                          and record["subrequests"] == broker.count, "Unexpected request counts")
                if broker.action:
                    r.require(broker.sealed and record["clicks"] == 1, "Unsealed interaction")
            r.require(proc.wait(timeout=10) == 0, "Reference did not exit cleanly")
            return record
        send(proc.stdin, broker.resource(item))


def _broker(pipe, engine, binary, version, row, home):
    try:
        os.setsid()
        # Only the broker has network access. The browser and Playwright
        # driver share a new empty network namespace and an ephemeral home.
        cmd = ["/usr/bin/unshare", "--user", "--map-current-user", "--net", "--pid", "--fork",
               "--kill-child=KILL", "--mount-proc", "--", sys.executable, "-I", "-B",
               str(Path(__file__).resolve()), engine, str(binary), str(os.stat("/proc/self/ns/net").st_ino)]
        env = dict(HOME=home, TMPDIR=home, PATH="/usr/bin:/bin", LANG="C.UTF-8")
        with subprocess.Popen(cmd, env=env, cwd=home, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                result = exchange(proc, version, row)
            finally:
                if proc.poll() is None:
                    proc.kill()
    except collect.Unavailable as error:
        result = {"result": "denied" if str(error) == "robots_denied" else "unavailable"}
    except (TimeoutError, subprocess.TimeoutExpired):
        result = {"result": "timeout"}
    except OSError:
        result = {"result": "unavailable"}
    except BaseException:
        result = {"result": "failed"}
    pipe.send_bytes(json.dumps(result).encode())
    pipe.close()


def run(engine, binary, version, row):
    import multiprocessing
    ctx = multiprocessing.get_context("fork")
    reader, writer = ctx.Pipe(duplex=False)
    with tempfile.TemporaryDirectory() as home, reader, writer:
        process = ctx.Process(target=_broker, args=(writer, engine, binary, version, row, home))
        process.start()
        writer.close()
        try:
            process.join(r.live.TIMEOUT)
            if process.is_alive():
                return {"result": "timeout"}
            return json.loads(reader.recv_bytes(2048), object_pairs_hook=r.unique)
        finally:
            if process.is_alive():
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    process.kill()
                process.join()
            process.close()


# The following code runs inside the disconnected namespace.
def seal_transport():
    """Require confirmation that the broker will refuse every further resource."""
    send(sys.stdout.buffer, {"seal": True})
    receipt = receive(sys.stdin.buffer)
    r.fields(receipt, ["sealed"])
    r.require(receipt["sealed"] is True, "Broker did not seal the transport")


# Count clicks from document start through the final extraction, including
# extra actions queued by the handler after the original dispatch returns.
COUNT_CLICKS = """(() => {
    let count = 0, blocked = false;
    document.addEventListener("securitypolicyviolation", event => {
        if (event.disposition === "enforce" && event.effectiveDirective.startsWith("script-src"))
            blocked = true;
    }, true);
    window.addEventListener("click", () => { count++; }, true);
    Object.defineProperty(window, "__dashdomStudyClicks", {get: () => blocked ? null : count});
})()"""

# Keep the initial read valid through the final in-page check, including
# mutations with queued callbacks that haven't run yet.
WATCH = """() => {
    let changed = false;
    const observer = new MutationObserver(() => { changed = true; });
    observer.observe(document, {childList:true, subtree:true, attributes:true, characterData:true});
    return () => {
        const stable = !changed && observer.takeRecords().length === 0;
        observer.disconnect();
        return stable;
    };
}"""

# Recheck the bound node and URL in the activation turn. A locator click
# could wait, retry or act on a replacement node. No pointer or form actions.
ACTIVATE = """(matches, {button, url, stable}) => {
    if (matches.length !== 1 || matches[0] !== button || location.href !== url ||
        window.__dashdomStudyClicks !== 0 ||
        !(button instanceof HTMLButtonElement) || button.getRootNode() !== document ||
        button.getAttribute("type")?.toLowerCase() !== "button" || button.form !== null ||
        button.matches("[form],[formaction],[formenctype],[formmethod],[formnovalidate],[formtarget]," +
                       "[popovertarget],[popovertargetaction],[command],[commandfor]") ||
        button.closest('form, a, area, [role~="link" i], [hidden], [inert], [aria-hidden="true" i], [aria-disabled="true" i]') ||
        button.matches(":disabled") || getComputedStyle(button).pointerEvents === "none" ||
        !button.checkVisibility({opacityProperty:true, visibilityProperty:true}) ||
        !Array.from(button.getClientRects()).some(rect => rect.width > 0 && rect.height > 0) ||
        !stable())
        return false;
    let count = 0, target;
    function clicked(event) { count++; target = event.target; }
    window.addEventListener("click", clicked, true);
    try { HTMLElement.prototype.click.call(button); }
    finally { window.removeEventListener("click", clicked, true); }
    return count === 1 && target === button && location.href === url;
}"""


def watch_action(context, page, issues):
    def blocked_socket(route):
        issues.add(True)
        route.close()

    def dismiss(dialog):
        issues.add(True)
        dialog.dismiss()

    context.route_web_socket("**/*", blocked_socket)
    page.on("dialog", dismiss)
    for event in ("popup", "download", "worker", "crash"):
        page.on(event, lambda _: issues.add(True))


class Activity:
    """Require the same quiet window for DOM mutations and page requests."""
    def __init__(self, page):
        self.page, self.pending, self.changes = page, set(), 0
        page.on("request", self.start)
        page.on("requestfinished", self.finish)
        page.on("requestfailed", self.finish)

    def start(self, request):
        self.pending.add(request)
        self.changes += 1

    def finish(self, request):
        self.pending.discard(request)
        self.changes += 1

    def settled(self):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            stamp = self.changes
            quiet = self.page.evaluate("""() => new Promise(resolve => {
                let timer;
                const watch = new MutationObserver(reset);
                const expiry = setTimeout(() => done(false), 10000);
                function done(value) {
                    watch.disconnect(); clearTimeout(timer); clearTimeout(expiry); resolve(value);
                }
                function reset() {
                    clearTimeout(timer);
                    timer = setTimeout(() => done(true), 300);
                }
                watch.observe(document, {childList:true, subtree:true, attributes:true, characterData:true});
                reset();
            })""")
            if not quiet or time.monotonic() > end:
                return False
            if not self.pending and stamp == self.changes:
                return True
        return False


def reference(browser, task):
    from collect_roster import observation, selector, wire_url
    row = task["row"]
    url = wire_url(row)
    action = "button" in row
    limit = request_limit(row)
    issues, subrequests = set(), 0
    texts = []
    sealed = False
    for enabled in (False, True):
        context = browser.new_context(locale=row["language"], java_script_enabled=enabled,
                                      service_workers="block", accept_downloads=False)
        try:
            page = context.new_page()
            activity = Activity(page)
            page.on("pageerror", lambda _: issues.add(True))
            context.on("page", lambda _: issues.add(True))
            if action:
                watch_action(context, page, issues)
                if enabled:
                    page.add_init_script(COUNT_CLICKS)
            initial = True

            def handle(route):
                nonlocal initial, subrequests
                req = route.request
                try:
                    if sealed:
                        issues.add(True)
                        route.abort()
                        return
                    if (initial and req.method == "GET" and req.resource_type == "document"
                            and req.url == url and req.frame == page.main_frame):
                        data = task["document"]
                        initial = False
                    elif enabled and req.resource_type in ("script", "fetch", "xhr"):
                        if (initial or req.method != "GET" or req.post_data_buffer is not None
                                or req.frame != page.main_frame or subrequests >= limit):
                            issues.add(True)
                            route.abort()
                            return
                        send(sys.stdout.buffer, dict(url=req.url, method=req.method, resource=req.resource_type))
                        data = receive(sys.stdin.buffer, 4 * 1024 * 1024)
                        subrequests += 1
                    else:
                        if (req.resource_type == "document" or req.method != "GET"
                                or (action and req.resource_type == "eventsource")):
                            issues.add(True)
                        route.abort()
                        return
                    route.fulfill(status=200, headers=data["headers"], body=base64.b64decode(data["body"]))
                except Exception:
                    issues.add(True)
                    route.abort()

            context.route("**/*", handle)
            response = page.goto(url, wait_until="load", timeout=60000)
            if action:
                page.on("framenavigated", lambda _: issues.add(True))
            if enabled and not activity.settled():
                return {"result": "timeout"}
            if initial or issues or response is None or response.status != 200 or page.url != url:
                return {"result": "partial"}
            stamp = activity.changes
            # Playwright's default CSS engine enters open shadow roots.
            # Match the native document selector for new class targets.
            engine = "css:light=" if "target_css" in row else "css="
            target = page.locator(engine + selector(row))
            if action and enabled:
                stable = page.evaluate_handle(WATCH)
            texts.append(Reference.texts(target))
            if enabled and (activity.pending or stamp != activity.changes or page.url != url):
                return {"result": "partial"}
            if action and not enabled:
                if len(texts[0]) >= 100 or any(len(t) >= 1000 for t in texts[0]):
                    return {"result": "partial"}
                if any(" ".join(t.split()) == row["after"] for t in texts[0]):
                    return {"result": "miss"}
            if action and enabled:
                from collect_roster import verify_initial
                current = texts.pop()
                try:
                    verify_initial(row, current)
                except ValueError:
                    return {"result": "miss"}
                if subrequests != limit or issues:
                    return {"result": "partial"}
                sealed = True
                context.on("request", lambda _: issues.add(True))
                seal_transport()
                buttons = page.get_by_role("button", name=row["button"], exact=True)
                if buttons.count() != 1:
                    return {"result": "miss"}
                handles = buttons.element_handles()
                if len(handles) != 1 or not handles[0].is_enabled() or not handles[0].is_visible():
                    return {"result": "miss"}
                if issues or activity.pending or stamp != activity.changes or page.url != url:
                    return {"result": "partial"}
                bound = {"button": handles[0], "url": url, "stable": stable}
                if buttons.evaluate_all(ACTIVATE, bound) is not True:
                    return {"result": "partial"}
                if not activity.settled():
                    return {"result": "timeout"}
                texts.append(Reference.texts(target))
                if (page.evaluate("window.__dashdomStudyClicks === 1") is not True
                        or issues or activity.pending or stamp != activity.changes or page.url != url):
                    return {"result": "partial"}
        finally:
            context.close()
    if issues:
        return {"result": "partial"}
    if action:
        return observation(row, *texts, 200, 1, subrequests, initial=current, clicks=1)
    return observation(row, *texts, 200, 1, subrequests)


def isolated():
    engine, path, parent_net = sys.argv[1:]
    r.require(os.stat("/proc/self/ns/net").st_ino != int(parent_net) and os.geteuid() != 0,
              "Network namespace required")
    from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright
    with sync_playwright() as pw:
        browser = (pw.firefox.launch(executable_path=path) if engine == "firefox" else
                   pw.chromium.launch(executable_path=path, chromium_sandbox=True))
        try:
            send(sys.stdout.buffer, {"version": browser.version})
            task = receive(sys.stdin.buffer, 4 * 1024 * 1024)
            if task is not None:
                try:
                    result = reference(browser, task)
                except PlaywrightTimeout:
                    result = {"result": "timeout"}
                send(sys.stdout.buffer, {"record": result})
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        isolated()
    except BaseException:
        sys.exit(1)
