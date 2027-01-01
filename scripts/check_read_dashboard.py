"""Verify published read reports and optionally exercise their controls in Chromium."""

import argparse
from base64 import b64encode
from collections import Counter
from datetime import datetime
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
import threading
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
sys.path.insert(0, str(ROOT / "benchmarks/compat"))
import live_workflows as live


class Run(NamedTuple):
    policy: str
    commit: str
    run_id: str
    version: str
    wider: bool = False
    development: bool = False


# Register studies in chronological order. Different development builds may
# share an executable version, so each keeps its own revision and workflow.
RUNS = {
    "baseline": Run("strict", "c450ad232779936090b2c61779db9346daaaf85e", "52580287620", "dashdom 1.0.0"),
    "recovery": Run("recover", "5fd2016614fc68da1b371757b56802a16b21cbc5", "52583230696", "dashdom 1.0.0"),
    "ac42533": Run("recover", "ac42533ee5f6c7c11bc69b7c962b7e6a1ad25a02", "52731477219", "dashdom 2.0.0"),
    "988061b": Run("recover", "988061b09bb71f1d93e01fd607a937331a406894", "52761524248", "dashdom 2.0.1",
                   wider=True),
    "256471c": Run("recover", "256471ca8286b02925fb50db7a232bc8cae17845", "53018902031", "dashdom 2.1.1",
                   wider=True, development=True),
    "bbfa588": Run("recover", "bbfa5881ae2c3f6584de22ce5434df531acbf03b", "53027280276", "dashdom 2.1.1",
                   wider=True, development=True),
    "00e2b0d": Run("recover", "00e2b0de6367e5009040c595ac028ca43925d926", "53086527881", "dashdom 2.1.1",
                   wider=True, development=True),
    "6b82827": Run("recover", "6b82827bc0b579592fddc7a38a91697c7d395d68", "53091236495", "dashdom 2.1.1",
                   wider=True, development=True),
    "5a448ef": Run("recover", "5a448ef8d3e963e779048268d963cb2e093cd7a8", "53113696121", "dashdom 2.1.1",
                   wider=True, development=True),
    "0cdcfcc": Run("recover", "0cdcfcc7438471dce4d55680b934a3d2424b3dff", "53132695532", "dashdom 2.1.1",
                   wider=True, development=True),
}
LATEST = next(reversed(RUNS))
ISSUES = {"exceptions", "blocked_sources", "failed_sources"}
# Redacted reports omit the original page text. Recomputing totals cannot
# independently detect a changed phrase match. Pin the reviewed bytes too.
INTEGRITY = {
    "baseline": "sha256-XKFQRRIoCSOXRQizsXtZ8+SRY+yTv+s8V6Z4J21DR6w=",
    "recovery": "sha256-haik99xsghqyUsqWC/XZEg+YkEC1PKWQofUAXPFFmH4=",
    "ac42533": "sha256-0TNe2vsK4ZJqlfuTjTFYCNioFmrp9KKPudpOMkLCzW0=",
    "988061b": "sha256-sG6GMlTgp7tuqCNNTZjQ8P8U5J5OOPoWIL4rC3zE0K0=",
    "256471c": "sha256-mwdhHLJGeQWQhPzdKwfIfKKlFLv9wv0ixtJSoR4rjRk=",
    "bbfa588": "sha256-HRmLFDrx33ohSzN9DW4IIwIqGaE1zL7PtPikOtZYdkg=",
    "00e2b0d": "sha256-UbySsKU01UwkPJyd55zh/gu7QGtn4Zn9KfmsMjI/kiI=",
    "6b82827": "sha256-090y1IWqNhfeb7A+RlgXHWQ7Pj3QDXTWoSGCI4zePDA=",
    "5a448ef": "sha256-0FMGRTiokyYKOTG46BYCwhm3Jwmz1xf8zf1VsYJNwys=",
    "0cdcfcc": "sha256-NZgbxbISve5nbkyW8xErDypURPoon1Dl9T+k5faeinQ=",
}


def validate(path, policy):
    raw = path.read_bytes()
    report = json.loads(raw)
    expected = RUNS.get(path.stem)
    if (not expected or policy != expected.policy
            or report.get("github_sha") != expected.commit or report.get("github_run_id") != expected.run_id
            or report.get("version") != expected.version
            or not re.fullmatch("[a-f0-9]{64}", report.get("binary_sha256", ""))):
        raise ValueError(f"{path.name} does not identify the expected build and CI run")
    start, finish = (datetime.fromisoformat(report[key]) for key in ("started", "finished"))
    if start.tzinfo is None or finish.tzinfo is None or finish <= start:
        raise ValueError(f"{path.name} has invalid run times")
    rows = report["cases"]
    tasks = live.plan()
    if (report["schema"] != 1 or report["mode"] != "public_js_read"
            or report.get("script_policy", "strict") != policy
            or report["plan_sha256"] != live.PLAN_SHA256 or live.digest(tasks) != live.PLAN_SHA256
            or len(rows) != 100 or len({row["id"] for row in rows}) != 100):
        raise ValueError(f"{path.name} is inconsistent with the public plan")
    allowed = {"id", "group", "language", "result", "robots", "subrequests", "denied",
               "over_budget", "http", "static_match", "candidates", "initialized", "matches"}
    if policy == "recover":
        allowed.update(ISSUES)
    for task, row in zip(tasks, rows, strict=True):
        if (set(row) - allowed
                or any(task[key] != row[key] for key in ("id", "group", "language"))):
            raise ValueError("Unexpected site or unreviewed fields in published report")
        if "static_match" in row:
            if type(row["static_match"]) is not bool or type(row.get("initialized")) is not bool:
                raise ValueError("Invalid HTML control")
            if policy == "recover" and not ISSUES.issubset(row):
                raise ValueError("Missing script diagnostics for recovery mode")
        for key in ISSUES.intersection(row):
            live.count(row[key], 64)
        if row["result"] in {"matched", "partial_match"}:
            partial_read = any(row.get(key) for key in ISSUES)
            for key, limit in (("robots", 599), ("subrequests", 8), ("denied", 65535),
                               ("over_budget", 65535), ("candidates", 1_000_000)):
                live.count(row.get(key), limit)
            if ("static_match" not in row or row["initialized"] is not True
                    or not 200 <= live.count(row.get("http"), 599) < 300
                    or not live.count(row.get("matches"), 100)
                    or partial_read != (row["result"] == "partial_match")):
                raise ValueError("Incorrect classification of a successful read")
    if report["summary"] != live.summarize(rows):
        raise ValueError(f"{path.name} has an inconsistent summary")
    if "sha256-" + b64encode(sha256(raw).digest()).decode("ascii") != INTEGRITY[path.stem]:
        raise ValueError(f"{path.name} differs from the reviewed recording")
    return report


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def failure_phase(row):
    if row["result"] == "javascript" and type(row.get("static_match")) is bool:
        if row.get("initialized") is True:
            return "After initialization"
        if row.get("initialized") is False:
            return "During initialization"
    return ""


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
                for index, name in enumerate((*reversed(RUNS), LATEST)):
                    report = reports[name]
                    if index:
                        page.locator(f'[id="{name}"]').press("Enter")
                        page.wait_for_url(origin + "compatibility.html?run=" + name)
                    page.wait_for_selector(f'[id="{name}"][aria-current="page"]')
                    assert page.locator('[aria-current="page"]').count() == 1
                    assert page.locator(".runs a").evaluate_all("links => links.map(link => link.id)") == list(reversed(RUNS))
                    page.wait_for_function("document.querySelectorAll('#sites tr').length === 100")
                    hosts = page.locator("#sites tr").evaluate_all(
                        "rows => rows.map(row => row.cells[0].firstChild.textContent)")
                    assert hosts == [row["id"] for row in report["cases"]]
                    phases = page.locator("#sites tr").evaluate_all(
                        """rows => rows.map(row => row.cells[3].querySelector(".failure-phase")?.textContent || "")""")
                    assert phases == [failure_phase(row) for row in report["cases"]]
                    assert page.locator("#score").text_content() == f'{report["summary"]["matched"]}/100'
                    assert "clean" in page.locator("#score").get_attribute("aria-label")
                    stamp = page.locator("#stamp").text_content()
                    assert report["version"].split()[1] in stamp and report["github_sha"][:7] in stamp
                    assert ("wider" in page.locator("#note").text_content()) == RUNS[name].wider
                    assert ("Development" in stamp) == RUNS[name].development
                    assert page.locator("#strip").evaluate("bar => bar.getAnimations({subtree:true}).length") == 0
                    assert page.locator("#run").get_attribute("href") == (
                        "https://github.com/DattaDhebe/dashdom/actions/runs/" + report["github_run_id"])
                    assert page.locator("#raw").evaluate("a => a.href") == origin + f"results/web-reads/{name}.json"
                    for width in (1280, 1060, 1059, 760, 591, 590, 390, 320):
                        page.set_viewport_size({"width": width, "height": 900})
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        links = page.locator(".runs a").evaluate_all(
                            "links => links.map(a => [a.offsetTop, a.scrollWidth <= a.clientWidth && a.offsetHeight >= 44])")
                        assert all(fits for _, fits in links)
                        columns = 4 if width >= 1060 else 2 if width >= 591 else 1
                        rows = Counter(top for top, _ in links)
                        assert list(rows.values()) == [min(columns, len(RUNS) - start)
                                                       for start in range(0, len(RUNS), columns)]
                    sequence = list(RUNS)
                    position = sequence.index(name)
                    previous = sequence[position - 1] if position else None
                    comparable = bool(previous and RUNS[previous].policy == RUNS[name].policy
                                      and RUNS[previous].wider == RUNS[name].wider)
                    toggle = page.locator("#toggle")
                    assert toggle.is_visible() == comparable
                    if comparable:
                        assert previous in toggle.text_content()
                        toggle.press("Enter")
                        page.wait_for_selector('#toggle[aria-pressed="true"]')
                        old = {row["id"]: row for row in reports[previous]["cases"]}

                        def category(row):
                            return (row["result"], row.get("static_match") if row["result"] == "matched" else None)

                        changed = [row["id"] for row in report["cases"] if category(row) != category(old[row["id"]])]
                        assert page.locator("#sites tr").evaluate_all(
                            "rows => rows.map(row => row.cells[0].firstChild.textContent)") == changed
                        assert page.locator("#sites .prior").count() == len(changed)
                        assert page.locator("#score").text_content() == f'{report["summary"]["matched"]}/100'
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        if changed:
                            page.fill("#search", changed[0])
                            assert page.locator("#sites .prior").count() >= 1
                        page.locator("button[type=reset]").press("Enter")
                        page.wait_for_function("document.querySelectorAll('#sites tr').length === 100")
                        assert toggle.get_attribute("aria-pressed") == "false"
                        assert not page.locator("#sites .prior").count()
                    page.select_option("#group", "web")
                    assert page.locator("#sites tr").count() == 10
                    page.fill("#search", "unknown.invalid")
                    assert page.locator("#empty").is_visible()
                    page.locator("button[type=reset]").press("Enter")
                    page.wait_for_function("document.querySelectorAll('#sites tr').length === 100")
                    for key, count in (("static", "already_in_html"), ("dynamic", "appeared_after_scripts"),
                                       ("partial_match", "partial_matches")):
                        expected = report["summary"].get(count, 0)
                        if expected:
                            page.select_option("#outcome", key)
                            assert page.locator("#sites tr").count() == expected
                        else:
                            assert page.locator(f'#outcome option[value="{key}"]').count() == 0
                    failures = [row for row in report["cases"] if row["result"] == "javascript"]
                    if failures:
                        page.select_option("#outcome", "javascript")
                        assert page.locator("#sites tr").count() == len(failures)
                        assert page.locator("#sites .failure-phase").all_text_contents() == [
                            failure_phase(row) for row in failures if failure_phase(row)]
                assert page.evaluate("""() => [
                    {result:"javascript"}, {result:"javascript", initialized:false},
                    {result:"javascript", static_match:true, initialized:null}
                ].every(row => !failurePhase(row))""")
                # A failed comparison leaves the current run and its filters usable.
                previous = list(RUNS)[-2]
                earlier = origin + f"results/web-reads/{previous}.json"
                page.route(earlier, lambda route: route.fulfill(json=reports[LATEST]))
                page.reload()
                page.locator("#toggle").wait_for(state="visible")
                page.locator("#toggle").press("Enter")
                page.wait_for_function("document.querySelector('#comparison').textContent.includes('Could not verify')")
                assert page.locator("#sites tr").count() == 100
                assert page.locator("#toggle").get_attribute("aria-pressed") == "false"
                assert page.locator("#score").text_content() == f'{reports[LATEST]["summary"]["matched"]}/100'
                page.unroute(earlier)
                page.locator("#toggle").press("Enter")
                page.wait_for_selector('#toggle[aria-pressed="true"]')
                page.locator("#toggle").press("Enter")
                assert page.locator("#sites tr").count() == 100
                # A stale or changed download must never populate the score.
                altered = dict(reports[LATEST], binary_sha256="0" * 64)
                page.route(origin + f"results/web-reads/{LATEST}.json",
                           lambda route: route.fulfill(json=altered))
                page.reload()
                page.wait_for_selector('#note[role="alert"]')
                assert not page.locator("#score").text_content()
                assert not page.locator("#chart").is_visible()
                assert not page.locator("#sites tr").count()
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", type=Path, help="also verify all views with this local browser")
    args = parser.parse_args()
    reports = {name: validate(DOCS / f"results/web-reads/{name}.json", run.policy)
               for name, run in RUNS.items()}
    print(f"Verified {len(reports)} published 100-site reports and their classifications")
    if args.chromium:
        check_ui(reports, args.chromium)
        print("Verified dashboard switching, results, filters and widths from 320 to 1280 px")


if __name__ == "__main__":
    main()
