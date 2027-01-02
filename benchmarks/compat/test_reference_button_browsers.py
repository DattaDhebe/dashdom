"""Exercise the reference worker against in-memory HTML only. No public credit."""
import argparse
import base64
from contextlib import contextmanager
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roster
import roster_reference as ref
from test_button_observation import CHILD_TARGET, CLASS_TARGET, class_target_markup


ROW = dict(id="schedule.invalid", url="https://schedule.invalid/times", language="en",
           target_id="departure", button="Show departures", before="Choose", after="12:30",
           documents=1, subrequests=0)
BUTTON = '<button type="button">Show departures</button>'


def fixture(*, button=BUTTON, absent=False, extra="", target_css=None):
    initial = "" if absent else '<p id="departure">Choose</p>'
    row = dict(ROW, before=None if absent else ROW["before"])
    if target_css:
        del row["target_id"]
        row["target_css"] = target_css
        initial = class_target_markup("Choose")
        # A shadow-root copy must not contribute another document match.
        extra += f"""
            const host = document.body.appendChild(document.createElement('div'));
            host.attachShadow({{mode:"open"}}).innerHTML = `{class_target_markup("Other")}`;
        """
    lookup = "document.querySelector('small.author')" if target_css else "document.getElementById('departure')"
    html = """<!doctype html><meta charset="utf-8"><main>""" + initial + button + """</main>
    <script>
    document.querySelector("button").addEventListener("click", () => {
        let output = """ + lookup + """;
        if (!output) {
            output = document.createElement("p");
            output.id = "departure";
            document.querySelector("main").append(output);
        }
        output.textContent = "12:30";
        """ + extra + """
    });
    </script>"""
    document = dict(headers={"content-type": "text/html; charset=utf-8"},
                    body=base64.b64encode(html.encode()).decode("ascii"))
    return dict(row=row, document=document)


def cases():
    yield "author-in-list", fixture(target_css=CLASS_TARGET), "pass"
    yield "direct-child", fixture(target_css=CHILD_TARGET), "pass"
    yield "initial-text", fixture(), "pass"
    yield "initial-absence", fixture(absent=True), "pass"
    yield "duplicate", fixture(button=BUTTON * 2), "miss"
    yield "title-duplicate", fixture(button=BUTTON + '<button type="button" title="Show departures"></button>'), "miss"
    blocked = fixture(button=BUTTON + '<script src="/forbidden"></script>')
    blocked["document"]["headers"]["content-security-policy"] = "script-src 'unsafe-inline'"
    yield "blocked-script", blocked, "partial"
    yield "disabled", fixture(button=BUTTON.replace("<button", "<button disabled")), "miss"
    yield "implicit-type", fixture(button="<button>Show departures</button>"), "partial"
    yield "form", fixture(button="<form>" + BUTTON + "</form>"), "partial"
    yield "link", fixture(button='<a href="#elsewhere">' + BUTTON + "</a>"), "partial"
    yield "override", fixture(button=BUTTON.replace("<button", '<button formaction="/other"')), "partial"
    yield "command", fixture(button=BUTTON.replace("<button", '<button commandfor="other"')), "partial"
    yield "popover", fixture(button=BUTTON.replace("<button", '<button popovertarget="other"')), "partial"
    yield "extra-click", fixture(extra="setTimeout(() => output.click(), 5);"), "partial"
    yield "navigation", fixture(extra='location.hash = "changed";'), "partial"
    yield "request", fixture(extra='fetch("/unexpected").catch(() => {});'), "partial"


def check(browser):
    # The real worker sees only the fulfilled document. A resource must
    # never even reach the broker, including the deliberate Fetch attempt.
    with patch.object(ref, "seal_transport") as seal, \
            patch.object(ref, "send", side_effect=AssertionError("Unexpected request")) as send, \
            patch.object(ref, "receive", side_effect=AssertionError("Unexpected reply")) as receive:
        passed = 0
        for name, task, expected in cases():
            seal.reset_mock()
            record = ref.reference(browser, task)
            seal.assert_called_once_with()
            send.assert_not_called()
            receive.assert_not_called()
            result = roster.outcome("interaction", task["row"], record)
            if result != expected:
                raise AssertionError(f"{name} expected {expected}, got {result}")
            passed += 1
        return passed


@contextmanager
def offline_browser(engine, executable):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        # Keep an unreachable local proxy as a backstop to the worker's
        # catch-all interception. There is no HTTP server or DNS lookup.
        options = dict(headless=True, timeout=30000, proxy={"server": "http://127.0.0.1:1"})
        if executable:
            options["executable_path"] = str(executable.resolve(strict=True))
        if engine == "firefox":
            browser = pw.firefox.launch(**options)
        else:
            if not executable:
                options["channel"] = "msedge" if engine == "edge" else "chrome"
            browser = pw.chromium.launch(chromium_sandbox=True, **options)
        try:
            yield browser
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, choices=("chrome", "edge", "firefox"))
    parser.add_argument("--executable", type=Path)
    args = parser.parse_args()
    with offline_browser(args.engine, args.executable) as browser:
        count = check(browser)
        print(args.engine, browser.version, count, "offline reference interaction checks passed")


if __name__ == "__main__":
    main()
