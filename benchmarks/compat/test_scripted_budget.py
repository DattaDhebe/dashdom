"""Exercise scripted request limits on loopback and in an intercepted browser."""
import argparse
import base64
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_roster as collector
import roster_reference as reference
from test_button_observation import Handler, check
from test_reference_button_browsers import offline_browser

ROW = dict(id="schedule.invalid", url="https://schedule.invalid/read", language="en",
           target_id="departure", after="12:30", documents=1)
SCRIPT = 'document.getElementById("departure").textContent = "12:30";'


def cases():
    for budget, count in ((0, 1), (1, 1), (1, 2)):
        html = '<!doctype html><p id="departure">Loading</p>'
        html += "".join(f'<script src="/{i}.js"></script>' for i in range(count))
        yield dict(ROW, subrequests=budget), html, count > budget


def native(binary):
    for row, html, excess in cases():
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.routes = {"/robots.txt": ("text/plain", "User-agent: *\nAllow: /\n"),
                             "/read": ("text/html", html), "/0.js": ("text/javascript", SCRIPT)}
            server.journal = []
            origin = f"http://127.0.0.1:{server.server_port}"
            thread = Thread(target=server.serve_forever, args=(0.03,), daemon=True)
            thread.start()
            try:
                proc = subprocess.run([binary, "--allow-private-network", "--allow-origin", origin,
                                       "crawl", origin + "/read", "--extract", collector.selector(row),
                                       *collector.native_options(row)], check=True, capture_output=True,
                                      timeout=20, stdin=subprocess.DEVNULL,
                                      env=dict(os.environ, NO_PROXY="*", no_proxy="*", TOKIO_WORKER_THREADS="2"))
            finally:
                server.shutdown()
                thread.join(timeout=2)
            expected = [("GET", "/robots.txt"), ("GET", "/read")] + [("GET", "/0.js")] * row["subrequests"]
            check(server.journal == expected, f"Unexpected loopback requests {server.journal!r}")
            report = json.loads(proc.stdout)
            stats = report["javascript"]
            check(stats["subrequests"] == row["subrequests"] and stats["over_budget"] == int(excess),
                  "Incorrect script accounting")
            if not excess:
                page, = report["pages"]
                check(page["control"]["texts"] == ["Loading"] and page["texts"] == [row["after"]],
                      "Expected a script-only result")
    print("DashDOM passed 3 loopback request checks")


def response(mime, text):
    return dict(headers={"content-type": mime}, body=base64.b64encode(text.encode()).decode("ascii"))


def intercepted(browser):
    for row, html, excess in cases():
        task = dict(row=row, document=response("text/html", html))
        with patch.object(reference, "send") as sent, \
                patch.object(reference, "receive", return_value=response("text/javascript", SCRIPT)) as received:
            record = reference.reference(browser, task)
        messages = [call.args[1] for call in sent.call_args_list]
        check(messages == [dict(url="https://schedule.invalid/0.js", method="GET",
                                resource="script")] * row["subrequests"], "Extra request reached the broker")
        check(received.call_count == row["subrequests"], "Unexpected response count")
        check(collector.r.outcome("scripted", row, record) == ("partial" if excess else "pass"),
              "Unexpected scripted outcome")
    print(browser.version, "passed 3 intercepted request checks")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dashdom", type=Path)
    mode.add_argument("--engine", choices=("chrome", "edge", "firefox"))
    cli.add_argument("--executable", type=Path)
    args = cli.parse_args()
    if args.dashdom:
        if args.executable:
            cli.error("--executable applies only to --engine")
        native(args.dashdom.resolve(strict=True))
    else:
        with offline_browser(args.engine, args.executable) as browser:
            intercepted(browser)
