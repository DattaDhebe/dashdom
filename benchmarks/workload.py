"""DashDOM workload v1. Each pair shares one immutable case and URL."""

from collections import Counter
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import quote
import hashlib
import json
import random
import time


GROUPS = {
    "documents": ("bulletin", "japanese", "long-article", "redirect"),
    "extraction": ("prices", "stock", "ratings", "tags"),
    "dynamic": ("promise", "timer", "fetch", "xhr"),
    "forms": ("platform", "lookup", "city", "combined"),
    "navigation": ("link", "chain", "choice", "via-redirect"),
}
TASKS = {name: group for group, names in GROUPS.items() for name in names}
ENGINES = ("dashdom", "lightpanda")
SEEDS = (375_923, 887_419)
BLOCKS = 40
FROZEN_SHA256 = "3e6f9fe366b62c26139c2066141f63904d777189d7d05eb28d5d83345c00d7ca"


def schedule(seed):
    """Block 0 is a complete warm-up, then 20 blocks per starting engine."""
    rng = random.Random(seed)
    starts = [ENGINES, ENGINES[::-1]] * (BLOCKS // 2)
    rng.shuffle(starts)
    for block, engines in enumerate([ENGINES, *starts]):
        order = rng.sample(list(TASKS), len(TASKS))
        yield block, engines, [case(name, rng.randrange(10**8, 10**9)) for name in order]


def workload_digest():
    """Pin the serialized schedules, inputs, routes and expected answers."""
    data = [(index, order, [vars(t) for t in tasks])
            for seed in SEEDS for index, order, tasks in schedule(seed)]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Case:
    name: str
    seed: int
    routes: dict
    answer: str | list
    selector: str = ""
    fields: tuple = ()
    clicks: int = 0

    @property
    def group(self):
        return TASKS[self.name]

    @property
    def prefix(self):
        return f"/{self.name}/{self.seed}/"

    def correct(self, result, requests):
        # The two form requests may arrive in either order. All actions must
        # happen exactly once, including the submitted query values.
        expected = [self.prefix] + [self.prefix + path for path in self.routes if path]
        if self.group == "forms":
            return (result == self.answer and requests[:1] == [self.prefix]
                    and Counter(requests) == Counter(expected))
        return result == self.answer and requests == expected


def case(name, seed):
    group = TASKS[name]
    n = seed % 997
    if group == "documents":
        title, text = {
            "bulletin": ("Bulletin", "Update"),
            "japanese": ("気象情報", "明日の天気"),
            "long-article": ("Article", "Paragraph " * 240),
            "redirect": ("Updated", "New location"),
        }[name]
        title, text = f"{title} {seed}", f"{text} {n}".replace("  ", " ")
        html = f"<title>{title}</title><main>{text}</main>"
        routes = {"": ("redirect", "latest"), "latest": html} if name == "redirect" else {"": html}
        return Case(name, seed, routes, [title, text])

    if group == "extraction":
        # Query over mixed matches and distractors. Reference filters run in Python.
        rows = [(i, f"sku-{n + i}", (i * seed + 17) % 1000) for i in range(1, 49)]
        html = "<section>" + "".join(
            f'<article data-stock="{i % 2}" class="{"featured" if i % 3 == 0 else "other"}">'
            f"<h2>{sku}</h2><b>{price}</b><i>{price % 5}</i><span>{sku}-tag</span></article>"
            for i, sku, price in rows
        ) + "</section><aside><b>999</b><span>extra</span></aside>"
        selector, expected = {
            "prices": ("section article > b", [str(p) for _, _, p in rows]),
            "stock": ('article[data-stock="1"] h2', [s for i, s, _ in rows if i % 2]),
            "ratings": ("article.featured i", [str(p % 5) for i, _, p in rows if i % 3 == 0]),
            "tags": ("section > article:nth-child(4n) span",
                     [f"{s}-tag" for i, s, _ in rows if i % 4 == 0]),
        }[name]
        return Case(name, seed, {"": html}, expected, selector)

    if group == "navigation":
        dest = f"Arrival {seed}"
        link = '<a id="next" href="step">Continue</a>'
        routes = {"": link, "step": f"<h1>{dest}</h1>"}
        if name == "choice":
            routes[""] = '<a href="wrong">Cancel</a>' + link
        if name in ("chain", "via-redirect"):
            routes["end"] = routes["step"]
            routes["step"] = (("redirect", "end") if name == "via-redirect"
                              else '<a id="next" href="end">Continue</a>')
        return Case(name, seed, routes, dest, clicks=2 if name == "chain" else 1)

    routes = {}
    fields = ()
    form = ""
    display = """
        function show(value) {
          const output = document.querySelector('output');
          output.textContent = '⟦' + value + '⟧';
          output.setAttribute('id', 'ready');
        }
    """
    if group == "dynamic":
        script = {
            "promise": f"Promise.resolve({seed}).then(v => show(v + 1));",
            "timer": f"setTimeout(() => show({seed} + 1), 2);",
            "fetch": "fetch('data').then(r => r.json()).then(o => show(o.value + 1));",
            "xhr": """const x = new XMLHttpRequest();
                      x.open('GET', 'data');
                      x.onload = () => show(JSON.parse(x.responseText).value + 1);
                      x.send();""",
        }[name]
        if name in ("fetch", "xhr"):
            routes["data"] = ("json", {"value": seed}, 0)
        expected = str(seed + 1)
    else:
        fields = {
            "platform": (("select", "linux"),),
            "lookup": (("input", f"ref-{n}"),),
            "city": (("input", "東京"),),
            "combined": (("select", "linux"), ("input", f"token-{n}")),
        }[name]
        form = '<form>' + "".join(
            '<select><option value="mac">Mac</option><option value="linux">Linux</option></select>'
            if kind == "select" else '<input type="text">' for kind, _ in fields
        ) + '<button type="submit">Send</button></form>'
        query = "+ '-' +".join(f"document.querySelector('{kind}').value" for kind, _ in fields)
        submitted = "-".join(value for _, value in fields)
        routes["submit?q=" + quote(submitted)] = ("json", {"id": seed}, 2 * (seed % 2))
        routes["rate"] = ("json", {"factor": n}, 2 * (1 - seed % 2))
        script = f"""
          document.querySelector('form').addEventListener('submit', event => {{
            event.preventDefault();
            const key = {query};
            Promise.all([
              fetch('submit?q=' + encodeURIComponent(key)).then(r => r.json()),
              fetch('rate').then(r => r.json())
            ]).then(([a,b]) => show(key + ':' + (a.id + b.factor)));
          }});
        """
        expected = f"{submitted}:{seed + n}"
    routes[""] = f"{form}<output></output><script>{display}{script}</script>"
    return Case(name, seed, routes, f"⟦{expected}⟧", fields=fields)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        response = self.server.routes.get(self.path)
        status, mime, location = 200, "text/html", None
        if response is None:
            status, body = 404, b""
        elif isinstance(response, str):
            body = ('<!doctype html><meta charset="utf-8">' + response).encode()
        elif response[0] == "redirect":
            status, body, location = 302, b"", response[1]
        else:
            _, data, delay_ms = response
            if delay_ms:
                time.sleep(delay_ms / 1000)
            mime, body = "application/json", json.dumps(data).encode()
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Site(ThreadingHTTPServer):
    def __init__(self):
        self.requests, self.routes = [], {}
        super().__init__(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server_port}"
        Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def install(self, task):
        self.routes = {task.prefix + path: value for path, value in task.routes.items()}
        return self.base + task.prefix

    def __exit__(self, *args):
        self.shutdown()
        self.server_close()
