"""Observe real React 18.3.1 scheduler messages during mount and hydration.

Use the two unmodified npm archives pinned by check_frameworks.py. The
fixture serves only local resources and never installs or downloads code.
"""
import argparse
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_frameworks as app


# Observe the channel constructed by React itself. The listener does not
# post, start the port or replace React's own onmessage callback. Restore
# the native constructor before the next library or app script runs.
BEFORE = b"""<output id="scheduler"></output><script>
(() => {
    const status = document.getElementById("scheduler");
    function record(value) {
        status.textContent = value;
        status.id = "scheduler-result";
    }
    if (typeof MessageChannel !== "function") {
        record("unsupported");
        return;
    }
    const Native = window.MessageChannel;
    window.MessageChannel = class extends Native {
        constructor() {
            super();
            const port = this.port1;
            port.addEventListener("message", event => {
                if (event instanceof MessageEvent && event.target === port && event.data === null)
                    record("delivered");
            }, {once:true});
        }
    };
    window.restoreSchedulerProbe = () => { window.MessageChannel = Native; };
})();
</script>"""
AFTER = b"""<script>
if (window.restoreSchedulerProbe) {
    window.restoreSchedulerProbe();
    delete window.restoreSchedulerProbe;
}
</script>"""


def instrument(packages, hydrate):
    routes = app.routes_for("react", packages, hydrate)
    mime, html = routes["/"]
    runtime = b'<script src="/react.production.min.js"></script>'
    if html.count(runtime) != 1:
        raise ValueError("React runtime tag changed")
    routes["/"] = (mime, html.replace(runtime, BEFORE + runtime + AFTER))
    return routes


def measure(binary, routes, mode):
    trace = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                trace.append(None)
                return self.send_error(400)
            trace.append(self.path)
            if self.path not in routes:
                return self.send_error(404)
            mime, body = routes[self.path]
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    row = dict(app_passed=False, scheduler="unobserved", passed=False, phase="startup")
    with app.LoopbackServer(Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            client = app.Worker("dashdom", binary, subprocess.DEVNULL)
            try:
                client.deadline = perf_counter_ns() + 60_000_000_000
                version = client.handshake()["server"]["version"]
                if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
                    raise ValueError("unexpected server version")
                row["version"] = version
                row["phase"] = "application"
                client.deadline = perf_counter_ns() + 25_000_000_000
                app.exercise(client, f"http://127.0.0.1:{server.server_port}", "react",
                             f'main[data-ready="{mode}"]')
                row["app_passed"] = True
                row["phase"] = "scheduler"
                client.call("dashdom_wait", selector="#scheduler-result", timeout_ms=5000)
                result = client.call("dashdom_extract", selector="#scheduler-result", text_only=True)
                if result["texts"] in (["delivered"], ["unsupported"]):
                    row["scheduler"] = result["texts"][0]
            finally:
                row["clean_exit"] = client.close()
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, TimeoutError):
            # An adapter failure must not count as proof of the timer fallback.
            row["error"] = "adapter"
        finally:
            server.shutdown()
            thread.join()
    row["requests"] = len(trace)
    if trace != ["/", "/react.production.min.js", "/react-dom.production.min.js",
                 app.spa_events.MISSING, app.spa_events.FALLBACK]:
        row["phase"] = "requests"
    elif not row.get("clean_exit"):
        row["phase"] = "shutdown"
    elif row["app_passed"] and row["scheduler"] == "delivered" and "error" not in row:
        row.update(phase="complete", passed=True)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", required=True, type=Path)
    parser.add_argument("--packages", required=True, type=Path)
    parser.add_argument("--output", type=Path, help="New JSON file, defaults to standard output")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("choose a new output path")
    try:
        binary = args.dashdom.resolve(strict=True)
        digest = sha256(binary.read_bytes()).hexdigest()
        inputs = {mode: instrument(args.packages, mode == "hydrated") for mode in ("mounted", "hydrated")}
        checks = {mode: measure(binary, routes, mode) for mode, routes in inputs.items()}
        if sha256(binary.read_bytes()).hexdigest() != digest:
            parser.error("browser changed during the run")
    except (OSError, ValueError):
        parser.error("expected a DashDOM executable and pinned React and ReactDOM archives")
    passed = all(row["passed"] for row in checks.values())
    report = dict(mode="react_channel_loopback", binary_sha256=digest, public_corpus_credit=0,
                  packages={name: pin for name, _, pin in app.RUNTIMES["react"]},
                  page_sha256={mode: sha256(routes["/"][1]).hexdigest() for mode, routes in inputs.items()},
                  checks=checks, passed=passed)
    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf8", newline="\n") as stream:
            stream.write(output)
    else:
        sys.stdout.write(output)
    if not passed:
        print("Expected verified React state and a delivered scheduler message in both modes.", file=sys.stderr)
    return int(not passed)


if __name__ == "__main__":
    sys.exit(main())
