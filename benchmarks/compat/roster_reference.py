"""Broker anonymous GETs for a fresh networkless Playwright reference worker."""

import base64
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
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


def request(host, address, path, language):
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
        r.require(response.status == 200 and headers.get("Content-Encoding", "identity").lower() == "identity"
                  and not headers.get("Content-Disposition"), "Unsupported response")
        body = response.read(collect.HTML_LIMIT + 1)
        r.require(len(body) <= collect.HTML_LIMIT, "Oversize response")
        safe = {}
        for name in ("content-type", "content-security-policy", "x-content-type-options",
                     "permissions-policy", "cross-origin-embedder-policy", "cross-origin-opener-policy",
                     "cross-origin-resource-policy", "referrer-policy"):
            values = headers.get_all(name, [])
            r.require(len(values) <= 1, "Ambiguous headers")
            if values:
                safe[name] = values[0]
        r.require("content-type" in safe, "Missing response type")
        return {"headers": safe, "body": base64.b64encode(body).decode("ascii")}
    finally:
        connection.close()


class Transport:
    def __init__(self, row):
        from collect_roster import wire_url
        self.host, self.language = row["id"], row["language"]
        self.address = collect.resolve(self.host)
        code, mime, body = collect.get(self.host, self.address, "/robots.txt",
                                       self.language, collect.ROBOTS_LIMIT)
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

    def read(self, url):
        r.require(isinstance(url, str) and url.isascii() and 0 < len(url) <= 4096
                  and url.startswith("https://" + self.host + "/")
                  and not any(ord(ch) <= 32 or ch in "\\#\x7f" for ch in url),
                  "Invalid URL")
        parts = urlsplit(url)
        r.require(parts.netloc == self.host and not parts.path.startswith("//"), "Unexpected authority")
        path = url[len("https://" + self.host):]
        delay = collect.robots_delay(self.rules, path)
        time.sleep(delay)
        return request(self.host, self.address, path, self.language)

    def resource(self, item):
        r.fields(item, ["url", "method", "resource"])
        r.require(item["method"] == "GET" and item["resource"] in ("script", "fetch", "xhr")
                  and self.count < 8, "Disallowed resource or budget")
        self.count += 1
        return self.read(item["url"])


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
        if isinstance(item, dict) and set(item) == {"record"}:
            record = item["record"]
            if record["result"] == "observed":
                r.require(record["documents"] == 1 and record["http"] == 200
                          and record["subrequests"] == broker.count, "Unexpected request counts")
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
    issues, subrequests = set(), 0
    texts = []
    for enabled in (False, True):
        context = browser.new_context(locale=row["language"], java_script_enabled=enabled,
                                      service_workers="block", accept_downloads=False)
        try:
            page = context.new_page()
            activity = Activity(page)
            page.on("pageerror", lambda _: issues.add(True))
            context.on("page", lambda _: issues.add(True))
            initial = True

            def handle(route):
                nonlocal initial, subrequests
                req = route.request
                try:
                    if (initial and req.method == "GET" and req.resource_type == "document"
                            and req.url == url and req.frame == page.main_frame):
                        data = task["document"]
                        initial = False
                    elif enabled and req.resource_type in ("script", "fetch", "xhr"):
                        if (initial or req.method != "GET" or req.post_data_buffer is not None
                                or req.frame != page.main_frame or subrequests >= 8):
                            issues.add(True)
                            route.abort()
                            return
                        send(sys.stdout.buffer, dict(url=req.url, method=req.method, resource=req.resource_type))
                        data = receive(sys.stdin.buffer, 4 * 1024 * 1024)
                        subrequests += 1
                    else:
                        if req.resource_type == "document" or req.method != "GET":
                            issues.add(True)
                        route.abort()
                        return
                    route.fulfill(status=200, headers=data["headers"], body=base64.b64decode(data["body"]))
                except Exception:
                    issues.add(True)
                    route.abort()

            context.route("**/*", handle)
            response = page.goto(url, wait_until="load", timeout=60000)
            if enabled and not activity.settled():
                return {"result": "timeout"}
            if initial or issues or response is None or response.status != 200 or page.url != url:
                return {"result": "partial"}
            stamp = activity.changes
            texts.append(Reference.texts(page.locator("css=" + selector(row))))
            if enabled and (activity.pending or stamp != activity.changes or page.url != url):
                return {"result": "partial"}
        finally:
            context.close()
    if issues:
        return {"result": "partial"}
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
