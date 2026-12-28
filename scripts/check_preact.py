"""Optional loopback SPA check. Supply an unmodified npm archive, no installation.

curl -fLo preact.tgz https://registry.npmjs.org/preact/-/preact-10.26.4.tgz
python scripts/check_preact.py target/debug/dashdom preact.tgz
python scripts/check_preact.py target/debug/dashdom preact.tgz --dynamic
"""

import argparse
import hashlib
import io
import sys
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from mcp_client import Worker


SHA256 = "3ee2f67884ecaad0652a3bb75d1b6734518dc276f0af653e9fb2d24bfc441c27"
STATIC = b'import {Component, h, render} from "preact";'
DYNAMIC = b'const {Component, h, render} = await import("preact");'
PAGE = """<!doctype html>
<meta charset="utf-8">
<main><section data-loading="true"><h1>Loading departures</h1></section></main>
<script type="importmap">{"imports":{"preact":"./preact.mjs"}}</script>
<script type="module">
%s

class Departures extends Component {
    state = {train: ""};
    componentDidMount() {
        history.replaceState(this.state, "", "/");
        window.addEventListener("popstate", e => this.setState(e.state));
    }
    choose(train) {
        history.pushState({train}, "", "/train/" + train);
        this.setState({train});
    }
    render(_, {train}) {
        const platforms = {G24: "Platform 4", N80: "Platform 7"};
        return h("section", null,
            h("h1", null, train ? "Train " + train : "Choose a train"),
            train && h("p", null, platforms[train]),
            Object.keys(platforms).filter(id => id !== train).map(id =>
                h("button", {key: id, onClick: () => this.choose(id)}, "Take " + id)));
    }
}
render(h(Departures), document.querySelector("main"));
</script>""".encode()


def exercise(browser, base):
    def check(path, *texts):
        page = browser.call("dashdom_extract", selector="h1, p, button", text_only=True)
        if page["url"] != base + path or page["texts"] != list(texts):
            raise RuntimeError(f"Expected {path} {texts}, received {page}")

    home = ("/", "Choose a train", "Take G24", "Take N80")
    first = ("/train/G24", "Train G24", "Platform 4", "Take N80")
    second = ("/train/N80", "Train N80", "Platform 7", "Take G24")
    browser.call("dashdom_navigate", url=base + "/")
    browser.call("dashdom_wait", selector="section:not([data-loading]) > button", text="Take G24")
    check(*home)
    for train, expected in [("G24", first), ("N80", second)]:
        browser.call("dashdom_click", target={"role": "button", "name": "Take " + train})
        check(*expected)
    for direction, expected in [("back", first), ("back", home), ("forward", first)]:
        browser.call("dashdom_go_" + direction)
        check(*expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--dynamic", action="store_true", help="Use a dynamic import with top-level await")
    args = parser.parse_args()
    data = args.archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        parser.error("Expected the official preact-10.26.4.tgz archive")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        module = archive.extractfile("package/dist/preact.mjs").read()
    page = PAGE % (DYNAMIC if args.dynamic else STATIC)
    routes = {"/": ("text/html", page), "/preact.mjs": ("text/javascript", module)}
    requests = []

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

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as site:
        threading.Thread(target=site.serve_forever, daemon=True).start()
        browser = Worker("dashdom", args.binary.resolve(), sys.stderr)
        try:
            browser.handshake()
            exercise(browser, f"http://127.0.0.1:{site.server_port}")
        finally:
            clean = browser.close()
            site.shutdown()
    if not clean or requests != list(routes):
        raise RuntimeError(f"Unexpected requests or unclean shutdown, {requests!r}")
    mode = "dynamic" if args.dynamic else "static"
    print(f"Preact 10.26.4 passed {mode} import, render, two clicks, two back steps and forward with two GETs.")


if __name__ == "__main__":
    main()
