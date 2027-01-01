"""Check the pinned Selenium example from source without visiting the live page."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import launch_pilot as pilot
from run import Reference
from check_home import routes, serve

SOURCE = "97179c187a27e230036f15ee8615213366ebd1ec8cc93ac70ef8afb8737331f3"
PAGE = "/simpleTest.html"


def trial(body, binary, chrome):
    from playwright.sync_api import sync_playwright

    pilot.r.require(hashlib.sha256(body).hexdigest() == SOURCE, "Expected the reviewed source bytes")
    task = pilot.candidates()[3]
    selector = pilot.r.target_selector(task)
    report = dict(source_sha256=SOURCE, task_sha256=pilot.r.digest(task), public_corpus_credit=0,
                  started=datetime.now(timezone.utc).isoformat(), host=platform.platform(),
                  workers={})
    for key, path in (("dashdom", binary), ("chrome", chrome)):
        with path.open("rb") as stream:
            report["workers"][key] = dict(sha256=hashlib.file_digest(stream, "sha256").hexdigest(), texts=[])
    native, reference = report["workers"].values()
    native["version"] = subprocess.check_output([binary, "--version"], text=True, timeout=10).strip()
    with patch.dict(routes.FILES, {PAGE: body}, clear=True), serve(routes.Fixture) as (server, origin):
        url = origin + PAGE
        for flags in (["--no-js"], []):
            output = subprocess.check_output([binary, "--allow-private-network", "--allow-origin", origin,
                                              "navigate", url, "--extract", selector, *flags], timeout=15)
            data = json.loads(output)
            pilot.r.require(data["url"] == url, "Unexpected navigation")
            native["texts"].append([element["text"] for element in data["elements"]])
        pilot.r.require(server.requests == [PAGE, PAGE], "Unexpected request")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=str(chrome))
            reference["version"] = browser.version
            try:
                for enabled in (False, True):
                    context = browser.new_context(java_script_enabled=enabled, service_workers="block")
                    visits, issues = [], []

                    def handle(route):
                        req = route.request
                        if not visits and req.method == "GET" and req.url == url and req.resource_type == "document":
                            visits.append(req.url)
                            route.fulfill(content_type="text/html; charset=utf-8", body=body)
                        else:
                            if req.resource_type != "image" or req.url != origin + "/icon.gif":
                                issues.append("request")
                            route.abort()

                    context.route("**/*", handle)
                    page = context.new_page()
                    page.on("pageerror", lambda _: issues.append("error"))
                    page.goto(url, wait_until="load", timeout=10000)
                    reference["texts"].append(Reference.texts(page.locator("css=" + selector)))
                    pilot.r.require(visits == [url] and not issues and page.url == url, "Unexpected page activity")
                    context.close()
            finally:
                browser.close()
    return report


def verify(report):
    task = pilot.candidates()[3]
    pins = pilot.r.read(pilot.RESULTS / "v2.1.1/packages.json")["executables"]
    workers = report["workers"]
    pilot.r.require(report["task_sha256"] == pilot.r.digest(task) and report["source_sha256"] == SOURCE
                    and report["public_corpus_credit"] == 0 and set(workers) == {"dashdom", "chrome"}
                    and workers["dashdom"]["sha256"] in pins.values()
                    and workers["dashdom"]["version"] == "dashdom 2.1.1", "Wrong source or worker")
    for record in workers.values():
        pilot.r.pin(record["sha256"])
        pilot.r.require(record["texts"] == [[""], [task["after"]]], "Wrong before or after value")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--out", type=Path)
    for arg in ("source", "dashdom", "chrome"):
        cli.add_argument("--" + arg, type=Path)
    args = cli.parse_args()
    if args.check:
        result = pilot.r.read(args.check)
    else:
        if not (args.source and args.dashdom and args.chrome):
            cli.error("Supply --source, --dashdom and --chrome")
        result = trial(args.source.read_bytes(), args.dashdom.resolve(), args.chrome.resolve())
        pilot.write(args.out, result)
    verify(result)
    print("Verified the local source comparison in both modes. Zero public study credit.")
