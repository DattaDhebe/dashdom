"""Exercise actual React and Vue production runtimes in a local DashDOM tab.

Use unmodified npm archives. Nothing is installed, evaluated by Python or
downloaded by this script. To prepare a directory, run in that directory:

    npm pack --ignore-scripts react@18.3.1 react-dom@18.3.1 vue@3.5.13

Then run from the repository root:

    python scripts/check_frameworks.py target/debug/dashdom /path/to/archives
    python scripts/check_frameworks.py target/debug/dashdom --dom-only
"""

import argparse
import hashlib
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import tarfile
import threading
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp_client import Worker
import spa_events


# Only extract the named member of the matching immutable tarball, in memory.
RUNTIMES = {
    "react": [
        ("react-18.3.1.tgz", "umd/react.production.min.js",
         "8d9bed01a672e7eaf387942d781ad47c6a43089a30a0306060f9fd5ac7870347"),
        ("react-dom-18.3.1.tgz", "umd/react-dom.production.min.js",
         "031d4427a99f2f3f6cac18bbbf308594a67e4f47d10f4896fdec446505b040e0"),
    ],
    "vue": [
        ("vue-3.5.13.tgz", "dist/vue.runtime.global.prod.js",
         "d28cf28245139a84ab37fa3aee023be0857d235ad5887af5d856ccbe57a0e1df"),
    ],
}

DOM = b"""<!doctype html>
<main></main><iframe></iframe><svg></svg><math></math>
<script>
const main = document.querySelector("main"), svg = document.querySelector("svg");
const tests = [
    document.defaultView === window, document instanceof Document,
    main instanceof HTMLElement, !(main instanceof HTMLIFrameElement),
    document.querySelector("iframe") instanceof HTMLIFrameElement,
    svg instanceof SVGElement, !(svg instanceof HTMLElement),
    document.querySelector("math") instanceof MathMLElement
];
main.textContent = tests.every(Boolean) ? "ready" : tests.join(",");
</script>"""

# The same render function uses the runtime's own reconciliation, event
# dispatch, state updates and keyed element moves for both implementations.
VIEW = """
history.replaceState({train: ""}, "", "/");
const root = document.querySelector("main");
const serverNodes = Array.from(root.querySelectorAll("section, h1, p, button"));
function mounted() {
    const nodes = Array.from(root.querySelectorAll("section, h1, p, button"));
    const reused = serverNodes.length === nodes.length &&
        serverNodes.every((node, i) => node === nodes[i]);
    root.setAttribute("data-ready", reused ? "hydrated" : "mounted");
}
function view(h, train, update) {
    const platforms = {G24: "Platform 4", N80: "Platform 7", B51: "Platform 2"};
    const trains = Object.keys(platforms).filter(id => id !== train);
    if (train) trains.push(train);
    function choose(id) {
        history.pushState({train: id}, "", "/train/" + id);
        update(id);
    }
    return h("section", {"data-train": train || "home"}, [
        h("h1", {key: "title"}, train ? "Train " + train : "Choose a train"),
        h("p", {key: "info"}, platforms[train] || "Departures"),
        ...trains.map(id => h("button", {key: id, onClick: () => choose(id)}, "Take " + id))
    ]);
}
"""

MOUNT = {
    "react": """
function App() {
    const [train, update] = React.useState("");
    React.useLayoutEffect(() => {
        mounted();
        const restore = event => update(event.state.train);
        window.addEventListener("popstate", restore);
        return () => window.removeEventListener("popstate", restore);
    }, []);
    return view(React.createElement, train, update);
}
if (serverNodes.length) {
    ReactDOM.hydrateRoot(root, React.createElement(App), {
        onRecoverableError: () => root.setAttribute("data-ready", "recovered")
    });
} else {
    ReactDOM.createRoot(root).render(React.createElement(App));
}
""",
    "vue": """
const create = serverNodes.length ? Vue.createSSRApp : Vue.createApp;
create({
    setup() {
        const train = Vue.ref("");
        const update = id => train.value = id;
        Vue.onMounted(mounted);
        window.addEventListener("popstate", event => update(event.state.train));
        return () => view(Vue.h, train.value, update);
    }
}).mount(root);
""",
}


def routes_for(name, directory, hydrate=False):
    routes = {"/": ("text/html", DOM)}
    if name == "dom":
        return routes
    # No indentation text nodes. The markup must match the runtime's initial
    # view exactly so a fallback client render cannot pass as hydration.
    server = ('<section data-train="home"><h1>Choose a train</h1><p>Departures</p>'
              '<button>Take G24</button><button>Take N80</button><button>Take B51</button></section>')
    page = '<!doctype html><meta charset="utf-8"><main>' + (server if hydrate else "") + '</main>'
    for filename, member, digest in RUNTIMES[name]:
        data = (directory / filename).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Expected the original {filename} npm archive")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            script = archive.extractfile("package/" + member).read()
        path = "/" + member.split("/")[-1]
        routes[path] = ("text/javascript", script)
        page += f'<script src="{path}"></script>'
    routes["/"] = ("text/html", (page + "<script>" + VIEW + MOUNT[name] + "</script>").encode())
    spa_events.instrument(routes)
    return routes


HOME = ("home", "/", "Choose a train", "Departures", "G24", "N80", "B51")
FIRST = ("G24", "/train/G24", "Train G24", "Platform 4", "N80", "B51", "G24")
SECOND = ("N80", "/train/N80", "Train N80", "Platform 7", "G24", "B51", "N80")
THIRD = ("B51", "/train/B51", "Train B51", "Platform 2", "G24", "N80", "B51")
STEPS = [(None, HOME), ("Take G24", FIRST), ("Take N80", SECOND),
         ("back", FIRST), ("back", HOME), ("forward", FIRST),
         ("Take B51", THIRD), ("back", FIRST), ("forward", THIRD)]


def exercise(browser, base, name, ready):
    browser.call("dashdom_navigate", url=base + "/")
    if name == "dom":
        result = browser.call("dashdom_extract", selector="main", text_only=True)
        if result["texts"] != ["ready"]:
            raise RuntimeError(f"DOM interface checks failed: {result['texts']}")
        return

    browser.call("dashdom_wait", selector=ready, timeout_ms=5000)
    refs = {}

    def check(train, path, title, info, *order):
        browser.call("dashdom_wait", selector=f'section[data-train="{train}"] > h1', text=title)
        page = browser.call("dashdom_extract", selector="h1, p, button")
        expected = [title, info, *("Take " + t for t in order)]
        if page["url"] != base + path or [e["text"] for e in page["elements"]] != expected:
            raise RuntimeError(f"{name} expected {path} {expected}, received {page}")
        for item in page["elements"][2:]:
            label, ref = item["text"], item["reference"]
            if refs.setdefault(label, ref) != ref:
                raise RuntimeError(f"{name} replaced keyed button {label} while reordering")

    for action, state in STEPS:
        if action in ("back", "forward"):
            browser.call("dashdom_go_" + action)
        elif action:
            browser.call("dashdom_click", target={"role": "button", "name": action})
        check(*state)
        if action:
            spa_events.check_trace(browser)


def run(args, name, routes, hydrate=False):
    requests = []
    mode = "hydrated" if hydrate else "mounted"
    ready = f'main[data-ready="{mode}"]'

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            if self.path not in routes:
                return self.send_error(404)
            mime, data = routes[self.path]
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as site:
        thread = threading.Thread(target=site.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{site.server_port}"
            if name != "dom":
                def verify_step(page, action, title):
                    page.locator(ready).wait_for()
                    state = next(step for _, step in STEPS if step[2] == title)
                    expected = [title, state[3], *("Take " + t for t in state[4:])]
                    if page.locator("h1, p, button").all_text_contents() != expected:
                        raise RuntimeError(f"{name} unexpected keyed update after {action}")

                spa_events.reference(args, f"{name} {mode}", base + "/", requests, [
                    (action, base + state[1], state[2]) for action, state in STEPS
                ], verify_step)
            browser = Worker("dashdom", args.binary.resolve(), sys.stderr)
            try:
                # A fresh debug executable can take over 15 seconds to start
                # on Windows. Keep that cost outside the workflow deadline.
                browser.deadline = perf_counter_ns() + 60_000_000_000
                browser.handshake()
                browser.deadline = perf_counter_ns() + 15_000_000_000
                exercise(browser, base, name, ready)
            finally:
                clean = browser.close()
        finally:
            site.shutdown()
            thread.join()
    if name != "dom":
        spa_events.verify_requests(requests)
    if not clean or [p for p in requests if p != spa_events.MISSING] != list(routes):
        raise RuntimeError(f"{name} unexpected requests or unclean shutdown, {requests!r}")
    check = ("element interfaces" if name == "dom" else
             f"{mode}, click propagation, lazy import recovery, three keyed updates and history branching")
    print(f"{name} passed {check} ({len(requests)} GETs).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("archives", type=Path, nargs="?")
    spa_events.add_reference_flags(parser)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dom-only", action="store_true", help="Run without third-party archives")
    mode.add_argument("--framework", choices=RUNTIMES, help="Run only the specified framework")
    args = parser.parse_args()
    if not args.dom_only and not args.archives:
        parser.error("supply an archive directory or use --dom-only")
    names = ["dom"] if args.dom_only else [args.framework] if args.framework else ["dom", *RUNTIMES]
    for name in names:
        run(args, name, routes_for(name, args.archives))
        if name != "dom":
            run(args, name, routes_for(name, args.archives, hydrate=True), hydrate=True)


if __name__ == "__main__":
    main()
