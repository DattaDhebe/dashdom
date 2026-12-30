"""Capture an opt-in DashDOM trace or inspect a saved trace entirely offline."""
import argparse
from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from socketserver import TCPServer
import sys
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "clients")]
from dashdom import DashDOM, DashDOMError
from recorder import MAX_TRACE_BYTES, Recorder, load_trace, validate_trace


def render(trace):
    """Render only the strict local schema. No external files, URLs or scripts."""
    data = json.dumps(validate_trace(trace), separators=(",", ":"), ensure_ascii=True)
    template = (HERE / "viewer.html").read_text(encoding="utf-8")
    script = template.split("<script>")[1].split("</script>")[0]
    digest = b64encode(sha256(script.encode()).digest()).decode()
    return template.replace("__SCRIPT_HASH__", digest).replace("__TRACE__", data.replace("<", "\\u003c"))


def read_trace(path):
    with path.open("rb") as source:
        return load_trace(source.read(MAX_TRACE_BYTES + 1))


def save(path, text):
    # Never truncate an input or an earlier observation.
    with open(path, "x", encoding="utf-8", newline="\n",
              opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
        out.write(text)


class LoopbackServer(ThreadingHTTPServer):
    """Serve a local fixture on an OS-assigned IPv4 loopback port."""

    def __init__(self, handler):
        super().__init__(("127.0.0.1", 0), handler)

    def server_bind(self):
        # HTTPServer.server_bind calls getfqdn even for a numeric address.
        # A slow system resolver can otherwise stall the demo before launch.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path == "/":
            body = b"""<!doctype html><title>Private schedule</title>
                <button>Check</button><output>Pending</output>
                <script>
                console.info('private-fixture');
                const output = document.querySelector('output');
                document.querySelector('button').onclick = () => {
                    console.warn('private-fixture', {value:42});
                    document.querySelector('button').disabled = true;
                    Promise.all([fetch('/slow'), fetch('/fast')]).then(() => {
                        output.textContent = 'Checked';
                        output.id = 'done';
                    });
                };
                </script>"""
        elif self.path in ("/slow", "/fast"):
            sleep(.07 if self.path == "/slow" else .01)
            body = b"ready"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def destination(url):
    if url is not None:
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.port == 0 or parts.fragment or "\\" in url or not url.isprintable()):
            raise ValueError("Expected one public HTTPS page")
        yield url, "https://" + parts.netloc
        return
    with LoopbackServer(Fixture) as server:
        thread = Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            origin = f"http://127.0.0.1:{server.server_port}"
            yield origin + "/", origin
        finally:
            server.shutdown()
            thread.join()


def observe(recorder, stream):
    rows = recorder.observe_batch()
    if stream is not None:
        for row in rows:
            # The saved dashboard has the full outline. Keep live output compact.
            row.pop("structure", None)
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)


def capture(binary, url, follow=0):
    demo = url is None
    with destination(url) as (address, origin), DashDOM(
            binary, allow_origins=[origin], allow_private_network=demo, https_only=not demo) as browser:
        recorder = Recorder(browser.tab("inspection"), structure=True)
        stream = sys.stderr if follow else None
        failed = False
        try:
            recorder.call("dashdom_navigate", url=address, view="overview")
            observe(recorder, stream)
            if demo:
                recorder.call("dashdom_click", target={"role": "button", "name": "Check"}, view="overview")
            if follow:
                deadline = monotonic() + follow
                for _ in range(4 * follow):
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        break
                    sleep(min(.25, remaining))
                    observe(recorder, stream)
            if demo:
                recorder.call("dashdom_wait", selector="#done", timeout_ms=5000)
            else:
                recorder.call("dashdom_wait", idle_ms=250, timeout_ms=5000)
            observe(recorder, stream)
        except DashDOMError:
            # Preserve partial measurements, without attaching error text.
            failed = True
        return recorder.trace(), failed, recorder.origin_ns


def summary(trace):
    events = trace["events"]
    return dict(schema=trace["schema"], dropped=trace["dropped"],
                calls=sum(row["kind"] == "call" for row in events),
                failures=sum(row.get("ok") is False for row in events),
                requests=sum(row["kind"] == "request" for row in events),
                samples=sum(row["kind"] == "sample" for row in events),
                console=sum(row["kind"] == "console" for row in events))


def capabilities(tools):
    """Check the advertised argument shapes needed by both capture modes."""
    schemas = {tool["name"]: tool["inputSchema"] for tool in tools}
    required = {
        "dashdom_navigate": {"url", "view"},
        "dashdom_click": {"target", "view"},
        "dashdom_wait": {"idle_ms", "selector", "timeout_ms"},
        "dashdom_history": set(),
        "dashdom_changes": {"since"},
        "dashdom_snapshot": set(),
        "dashdom_network": {"document_id", "after"},
    }

    def properties(name):
        return schemas.get(name, {}).get("properties", {})

    def supports_overview(name):
        spec = properties(name).get("view", {})
        if spec.get("$ref") == "#/$defs/View":
            spec = schemas[name].get("$defs", {}).get("View", {})
        return any(option.get("const") == "overview" or "overview" in option.get("enum", [])
                   for option in [spec, *spec.get("oneOf", [])])

    ready = all(fields | {"session_id"} <= properties(name).keys()
                for name, fields in required.items())
    ready = ready and all(supports_overview(name) for name in ("dashdom_navigate", "dashdom_click"))
    network = properties("dashdom_network")
    return dict(ready=ready, timing="timing" in network, console="console" in network,
                structure="structure" in properties("dashdom_snapshot"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("trace", help="Start a fresh browser and write one local JSON trace")
    record.add_argument("--binary", required=True, type=Path)
    input_group = record.add_mutually_exclusive_group(required=True)
    input_group.add_argument("--demo", action="store_true", help="Use only a temporary loopback fixture")
    input_group.add_argument("--url", help="Read one authorized public HTTPS page with scripts enabled")
    record.add_argument("--output", type=Path, required=True)
    record.add_argument("--follow", type=int, choices=range(1, 31), metavar="SECONDS", default=0,
                        help="Sample for 1 to 30 seconds and stream metadata as JSON lines to stderr")
    benchmark = commands.add_parser("benchmark", help="Verify stored studies and save an offline history page")
    benchmark.add_argument("--output", type=Path, required=True)
    check = commands.add_parser("doctor", help="Check local MCP support without navigating")
    check.add_argument("--binary", required=True, type=Path)
    for command in ("inspect", "dashboard", "otel"):
        sub = commands.add_parser(command, help="Read a saved trace offline")
        sub.add_argument("trace", type=Path)
        if command != "inspect":
            sub.add_argument("--output", type=Path, required=True)
        if command == "otel":
            sub.add_argument("--origin-ns", type=int, required=True, help="Recorder start in Unix nanoseconds")
    args = parser.parse_args(argv)
    if args.command == "benchmark":
        project = HERE.parents[1]
        sys.path.insert(0, str(project / "scripts"))
        from benchmark_history import history
        content = json.dumps(history(), separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
        template = (project / "docs/history.html").read_text(encoding="utf-8")
        marker = '<script type="application/json" id="history">null</script>'
        if template.count(marker) != 1:
            raise ValueError("Missing history block")
        save(args.output, template.replace(marker, marker.replace(">null<", ">" + content + "<")))
        return 0
    if args.command == "doctor":
        with DashDOM(args.binary.resolve(strict=True), https_only=True) as browser:
            report = capabilities(browser.tools)
            print(json.dumps(report))
            return int(not report["ready"])
    if args.command == "trace":
        if args.output.exists() or args.output.is_symlink():
            raise FileExistsError
        trace, failed, origin_ns = capture(args.binary.resolve(strict=True), args.url, args.follow)
        save(args.output, json.dumps(trace, separators=(",", ":")))
        print(json.dumps(dict(summary(trace), failed=failed, origin_ns=origin_ns)))
        return int(failed)
    trace = read_trace(args.trace)
    if args.command == "dashboard":
        save(args.output, render(trace))
    elif args.command == "otel":
        from otel import export_trace
        save(args.output, json.dumps(export_trace(trace, args.origin_ns), separators=(",", ":")))
    else:
        print(json.dumps(summary(trace)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FileExistsError:
        sys.exit("Choose an unused output file.")
    except (OSError, ValueError, DashDOMError, KeyError, TypeError):
        sys.exit("Could not process this trace. Check the command, file, browser and input limits.")
