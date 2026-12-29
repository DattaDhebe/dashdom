"""Verify published read reports and optionally exercise their controls in Chromium."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
sys.path.insert(0, str(ROOT / "benchmarks/compat"))
import live_workflows as live


def validate(path, policy):
    report = json.loads(path.read_bytes())
    rows = report["cases"]
    if (report["schema"] != 1 or report["mode"] != "public_js_read"
            or report.get("script_policy", "strict") != policy
            or report["plan_sha256"] != live.PLAN_SHA256
            or report["summary"] != live.summarize(rows)):
        raise ValueError(f"{path.name} is inconsistent with the public plan")
    allowed = {"id", "group", "language", "result", "robots", "subrequests", "denied",
               "over_budget", "http", "static_match", "candidates", "initialized", "matches"}
    if policy == "recover":
        allowed.update({"exceptions", "blocked_sources", "failed_sources"})
    for task, row in zip(live.plan(), rows, strict=True):
        if (set(row) - allowed
                or any(task[key] != row[key] for key in ("id", "group", "language"))):
            raise ValueError("Unexpected site or unreviewed fields in published report")
        if row["result"] in {"matched", "partial_match"}:
            partial_read = any(row.get(key) for key in ("exceptions", "blocked_sources", "failed_sources"))
            if (not row["initialized"] or not 1 <= row["matches"] <= 100
                    or partial_read != (row["result"] == "partial_match")):
                raise ValueError("Incorrect classification of a successful read")
    return report


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def check_ui(reports, chromium):
    from playwright.sync_api import sync_playwright

    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=DOCS)) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=str(chromium.resolve()))
                page = browser.new_page(reduced_motion="reduce")
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                origin = f"http://127.0.0.1:{server.server_port}/"
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin)
                           else route.abort())
                page.goto(origin + "compatibility.html")
                for name in ("recovery", "baseline"):
                    report = reports[name]
                    if name == "baseline":
                        page.locator("#baseline").press("Enter")
                    page.wait_for_selector(f'#{name}[aria-current="page"]')
                    page.wait_for_function("document.querySelectorAll('#sites tr').length === 100")
                    assert page.locator("#score").text_content() == f'{report["summary"]["matched"]}/100'
                    assert page.locator("#run").get_attribute("href").endswith(report["github_run_id"])
                    assert page.locator("#raw").get_attribute("href").endswith(name + ".json")
                    for width in (1280, 760, 390, 320):
                        page.set_viewport_size({"width": width, "height": 900})
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.select_option("#group", "web")
                    assert page.locator("#sites tr").count() == 10
                    page.fill("#search", "unknown.invalid")
                    assert page.locator("#empty").is_visible()
                    page.locator("button[type=reset]").press("Enter")
                    page.wait_for_function("document.querySelectorAll('#sites tr').length === 100")
                    key = "partial_match" if name == "recovery" else "static"
                    expected = report["summary"].get("partial_matches", report["summary"]["already_in_html"])
                    page.select_option("#outcome", key)
                    assert page.locator("#sites tr").count() == expected
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", type=Path, help="also verify both views with this local browser")
    args = parser.parse_args()
    reports = {name: validate(DOCS / f"results/web-reads/{name}.json", policy)
               for name, policy in (("baseline", "strict"), ("recovery", "recover"))}
    print("Verified both published 100-site reports and their classifications")
    if args.chromium:
        check_ui(reports, args.chromium)
        print("Verified dashboard switching, results, filters and widths from 320 to 1280 px")


if __name__ == "__main__":
    main()
