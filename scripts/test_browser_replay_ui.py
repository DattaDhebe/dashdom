"""Exercise the benchmark replay offline against the published Windows reports."""

import argparse
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
from urllib.parse import urlsplit

DOCS = Path(__file__).resolve().parents[1] / "docs"
ORIGIN = "http://benchmark.invalid/"
PAGE = ORIGIN + "browsers.html"
RELEASES = ("v1.8.0", "v1.9.0", "v2.0.0", "v2.0.1", "v2.0.2", "v2.1.0", "v2.1.1")
SOURCES = ("5fd2016", "cf23c3d", "20b7a85", "1638528", "5c0e7ed", "991a76e",
           "679d0c7", "9831804", "113c270", "8fd8e8d", "4275478")
BUILDS = (*RELEASES, "v1.0.0", *SOURCES)
ICONS = {"icons/dashdom.svg", *(f"icons/{name}.png" for name in ("chrome", "edge", "brave", "firefox", "webkit"))}


def report_for(build):
    if build in RELEASES:
        return f"results/release-windows/{build}/timing/report.json"
    if build == "v1.0.0":
        return "results/desktop-windows/report.json"
    return f"results/engine-{build}/timing/report.json"


def read_inputs():
    paths = [report_for(build) for build in BUILDS]
    paths.extend(f"results/{build}/packages.json" for build in RELEASES)
    return {name: json.loads((DOCS / name).read_bytes()) for name in paths}


def milliseconds(value):
    # Intl.NumberFormat rounds decimal half ties away from zero.
    return f"{Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"


def damaged_copy(source, damage, package):
    row = deepcopy(source)
    if package:
        if damage == "package-version":
            row["version"] = "0.0.0"
        elif damage == "package-digest":
            row["executables"]["win32-x64"] = "0" * 64
        elif damage == "malformed":
            row["executables"]["win32-x64"] = "bad"
    elif damage == "executable-version":
        row["browsers"]["dashdom"]["version"] = "0.0.0"
    elif damage == "executable-digest":
        row["browsers"]["dashdom"]["sha256"] = "0" * 64
    elif damage == "malformed":
        row["browsers"]["dashdom"]["sha256"] = "bad"
    elif damage == "workload":
        row["host"]["workload"] = "other"
    elif damage == "answers":
        row["results"]["chrome"]["correct"] -= 1
    elif damage == "time":
        row["results"]["webkit"]["groups"]["forms"]["p95_ms"] = 0
    return row


def check_widths(page):
    for width in (1280, 760, 390, 320):
        page.set_viewport_size({"width": width, "height": 980})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        assert page.locator("#rows li").evaluate_all("""rows => rows.every(row => {
            const rect = name => row.querySelector(name).getBoundingClientRect();
            return rect('.browser').right <= rect('.time').left + 1 &&
                rect('.time').right <= rect('.speedup').left + 1 &&
                ['.time', '.speedup'].every(name => {
                    const node = row.querySelector(name);
                    return node.scrollWidth <= node.clientWidth + 1;
                });
        })"""), ("column overflow", width)


def check_controls(page, report):
    page.locator("#replay").click()
    assert page.locator("#finished").text_content() == "0 of 6"
    page.locator("#play").click()
    assert page.locator("#finished").text_content() == "1 of 6"
    page.locator("#scrub").press("End")
    assert page.locator("#finished").text_content() == "6 of 6"
    page.select_option("#scope", "forms")
    page.locator('input[value=p95_ms]').check()
    expected = report["results"]["dashdom"]["groups"]["forms"]["p95_ms"]
    assert page.locator("li.dashdom .time span").text_content() == milliseconds(expected)


def check(executable):
    from playwright.sync_api import sync_playwright

    data = read_inputs()
    errors, fetches = [], []
    damage = None

    def serve(route):
        # No listener or fallback to the network, including for unknown build selectors.
        url = route.request.url
        name = urlsplit(url).path.removeprefix("/")
        if url.startswith(ORIGIN) and route.request.method == "GET":
            if name == "browsers.html":
                return route.fulfill(path=DOCS / name, content_type="text/html; charset=utf-8")
            if name in ICONS:
                return route.fulfill(path=DOCS / name)
            if name in data:
                fetches.append(name)
                package = name.endswith("packages.json")
                if damage == "missing" and package:
                    return route.fulfill(status=404)
                if damage:
                    return route.fulfill(json=damaged_copy(data[name], damage, package))
                return route.fulfill(path=DOCS / name, content_type="application/json")
        errors.append("Unexpected request " + url)
        return route.abort()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=str(executable.resolve()) if executable else None)
        context = browser.new_context(viewport={"width": 1280, "height": 980}, reduced_motion="reduce",
                                      service_workers="block", offline=True)
        context.route("**/*", serve)
        page = context.new_page()
        page.set_default_timeout(10000)
        page.on("pageerror", lambda error: errors.append(str(error)))

        def ready(tag, *, default=False):
            page.locator("#chart").wait_for()
            assert not errors, errors
            link = page.locator("#runs [aria-current='page']")
            assert link.count() == 1 and link.get_attribute("data-build") == tag and link.is_visible()
            assert page.url == (PAGE if default else PAGE + "?build=" + tag)
            report = report_for(tag)
            assert page.locator("#report-link").evaluate("a => a.href") == ORIGIN + report
            expected = [report]
            if tag in RELEASES:
                assert page.locator("#build-label").text_content() == "Windows x64 ZIP · " + tag
                expected.append(f"results/{tag}/packages.json")
                assert page.locator("#package-link").evaluate("a => a.href") == ORIGIN + expected[-1]
            assert sorted(fetches) == sorted(expected), (tag, fetches)
            fetches.clear()
            assert page.locator("#package-link").is_visible() == (tag in RELEASES)
            assert page.locator("#score").text_content() == "1,600 / 1,600"
            assert page.locator("#finished").text_content() == "6 of 6"
            page.wait_for_function("""() => {
                const icons = Array.from(document.querySelectorAll('.runner img'));
                return icons.length === 6 && icons.every(i => i.complete && i.naturalWidth);
            }""")
            assert set(page.locator(".runner img").evaluate_all(
                "imgs => imgs.map(i => i.getAttribute('src'))")) == ICONS
            assert page.locator("#rows li").count() == 6
            assert page.locator("#rows li.dashdom small").first.text_content() == (
                tag if tag in SOURCES else tag[1:])
            results = data[report]["results"]
            baseline = results["dashdom"]["block"]["median_ms"]
            for name, item in results.items():
                value = item["block"]["median_ms"]
                assert page.locator(f"li.{name} .time span").text_content() == milliseconds(value)
                # toFixed(1) rounds the quotient before any display rounding of the inputs.
                ratio = Decimal(value / baseline).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                assert page.locator(f"li.{name} .ratio").text_content() == f"{ratio}×"

        page.goto(PAGE)
        ready(RELEASES[-1], default=True)
        assert page.locator("#releases a").evaluate_all(
            "links => links.map(a => a.dataset.build)") == list(reversed(RELEASES))
        check_widths(page)
        assert page.locator("#source-builds").evaluate("e => !e.open")
        assert page.locator("#runs a").count() == len(BUILDS) == 19
        for tag in BUILDS:
            if tag == "v1.0.0":
                page.locator("#source-builds summary").press("Enter")
            page.locator(f'#runs [data-build="{tag}"]').press("Enter")
            page.wait_for_url(PAGE + "?build=" + tag)
            ready(tag)
            if tag in RELEASES or tag in ("v1.0.0", "4275478"):
                check_widths(page)
                check_controls(page, data[report_for(tag)])
        print(f"Passed default, {len(BUILDS)} build links, controls, logos, ratios and widths from 320 to 1280 px.")
        for damage in ("missing", "package-version", "package-digest", "executable-version",
                       "executable-digest", "malformed", "workload", "answers", "time"):
            page.goto(PAGE)
            page.wait_for_function("document.querySelector('#loading').textContent.includes('could not')")
            assert page.locator("#chart").is_hidden() and page.locator("#verified").is_hidden()
        fetches.clear()
        damage = None
        for invalid in ("v9.9.9", "bad0000", "../invalid", "constructor", "%5Binvalid%5D"):
            page.goto(PAGE + "?build=" + invalid)
            assert page.locator("#chart").is_hidden() and page.locator("#report-link").is_hidden()
            assert not fetches and not errors, (fetches, errors)
        print("Rejected nine damaged inputs and five unknown selectors.")
        page.emulate_media(reduced_motion="no-preference")
        page.goto(PAGE)
        page.wait_for_function("document.getElementById('scrub').valueAsNumber > 0")
        page.locator("#play").click()
        assert page.locator("#play-label").text_content() == "Play"
        assert not errors, errors
        context.close()
        browser.close()
    print("Animated playback and pause passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", type=Path, help="local Chrome executable, defaults to Playwright Chromium")
    check(parser.parse_args().executable)
