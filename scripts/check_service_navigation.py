"""Read a GOV.UK Frontend 6.6.0 menu and accordion over loopback (Python 3.11+).

Supply --packages DIR containing govuk-frontend-6.6.0.tgz, --dashdom PATH
and --output NEW.json. For local Playwright add --browser chrome --chrome
PATH, or repeat --browser with edge, firefox or webkit. A failed control
or read exits nonzero.
"""

import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_scheduled_callbacks import ENGINES, digest, launch, recovery


ARCHIVE = "govuk-frontend-6.6.0.tgz"
SCRIPT = "/all.bundle.js"
CSS = "govuk-frontend.min.css"
PINS = {
    ARCHIVE: "52c4eb554e54d8a6e4ba801e9da5ec3a5b930fd2f117a39677f0b6296e954751",
    SCRIPT[1:]: "7656fa3678df6338e6a9a844a9736e4c149a33c755b4d0b851c79cd50c3449bb",
    CSS: "cda09c60ce00d90a4886f096817e237cdefcb7ff267e4cfe9816fb98a7d17b7f",
}
CSP = recovery.CSP + "; style-src 'unsafe-inline'"


def unpack(directory):
    data = (directory / ARCHIVE).read_bytes()
    if sha256(data).hexdigest() != PINS[ARCHIVE]:
        raise ValueError("unexpected GOV.UK Frontend archive")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        def read(name):
            body = archive.extractfile("package/dist/govuk/" + name).read()
            if sha256(body).hexdigest() != PINS[name]:
                raise ValueError("unexpected GOV.UK Frontend asset")
            return body.decode("utf8")

        return read(SCRIPT[1:]), read(CSS)


def section(i, title, content):
    return f"""<div class="govuk-accordion__section">
    <div class="govuk-accordion__section-header">
        <h2 class="govuk-accordion__section-heading">
            <span class="govuk-accordion__section-button" id="travel-heading-{i}">{title}</span>
        </h2>
    </div>
    <div id="travel-content-{i}" class="govuk-accordion__section-content">{content}</div>
</div>"""


ACCORDION = ('<div id="travel" class="govuk-accordion" data-module="govuk-accordion">'
             + section(1, "Apply", "London office") + section(2, "Collect", "Monday 09:30") + "</div>")
EXPAND = """
new GOVUKFrontend.Accordion(document.getElementById("travel"));
const buttons = document.querySelectorAll("button.govuk-accordion__section-button");
const all = document.querySelector(".govuk-accordion__show-all");
function state(i, expanded) {
    const b = buttons[i], c = document.getElementById(b.getAttribute("aria-controls"));
    return b.getAttribute("aria-expanded") === String(expanded) &&
        c.getAttribute("hidden") === (expanded ? null : "until-found");
}
if (buttons.length !== 2 || !state(0, false) || !state(1, false)) throw Error("initial");
buttons[1].click();
if (!state(0, false) || !state(1, true)) throw Error("single click");
const slot = document.getElementById(buttons[1].getAttribute("aria-controls")).textContent;
all.click();
if (!state(0, true) || !state(1, true) || all.getAttribute("aria-expanded") !== "true") throw Error("expand");
all.click();
if (!state(0, false) || !state(1, false) || all.getAttribute("aria-expanded") !== "false") throw Error("collapse");
output("Collect at " + slot);
"""
MENU = """<section id="service" class="govuk-service-navigation" data-module="govuk-service-navigation">
<nav aria-label="Menu"><button type="button" class="govuk-service-navigation__toggle govuk-js-service-navigation-toggle"
aria-controls="navigation" hidden>Menu</button>
<ul id="navigation" class="govuk-service-navigation__list">
<li><a href="/travel/apply">Apply</a></li>
<li><a href="/travel/collect">Collect</a></li>
</ul></nav></section>"""
NAVIGATE = """
new GOVUKFrontend.ServiceNavigation(document.getElementById("service"));
const toggle = document.querySelector("button");
const menu = document.getElementById(toggle.getAttribute("aria-controls"));
if (toggle.getAttribute("aria-hidden") !== "true" || !toggle.hasAttribute("hidden") ||
    menu.hasAttribute("hidden")) throw Error("menu collapsed");
const link = menu.querySelectorAll("a")[1];
output(link.textContent + ": " + link.getAttribute("href"));
"""
SUPPORT = """
document.body.className += ' js-enabled' +
    ('noModule' in HTMLScriptElement.prototype ? ' govuk-frontend-supported' : '');
"""
OUTPUT = """
function output(value) {
    const main = document.querySelector("main");
    main.textContent = value;
    main.id = "done";
}
"""


def cases(css):
    def make(markup, script=NAVIGATE, expected="Collect: /travel/collect", setup=""):
        body = (markup + "<script>" + SUPPORT + setup + "</script>"
                + f'<script src="{SCRIPT}"></script><script>' + OUTPUT + script + "</script>")
        if expected in body:
            raise ValueError("answer already present")
        return recovery.case(body, expected, script=SCRIPT)

    return {
        "accordion": make(ACCORDION, EXPAND, "Collect at Monday 09:30"),
        "inline": make(MENU, setup='document.documentElement.style.setProperty('
                                   '"--govuk-breakpoint-tablet","40.0625rem");'),
        "root": make("<style>:root{--govuk-breakpoint-tablet:40.0625rem;}</style>" + MENU),
        "stylesheet": make("<style>" + css + "</style>" + MENU),
    }


def native(binary, origin, test, row):
    url = origin + recovery.PAGE
    cmd = [binary, "--allow-private-network", "--allow-origin", origin, "crawl", url,
           "--javascript", "--compare-static", "--extract", "main", "--limit", "1",
           "--max-pages", "1", "--max-depth", "0", "--concurrency", "1", "--delay-ms", "0",
           "--max-subrequests", "1", "--idle-ms", "80", "--wait-for", "main#done"]
    proc = subprocess.run(cmd, capture_output=True, timeout=30,
                          env=dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1"))
    if proc.returncode:
        return "process"
    report = json.loads(proc.stdout)
    page, = report["pages"]
    if page["url"] != url or page["status"] != 200:
        return "navigation"
    if report["javascript"] != dict(subrequests=1, blocked_by_robots=0, over_budget=0):
        return "budget"
    control = page["control"]
    row["static"] = control["texts"] == ["Wait"] and control["script_candidates"] == 3
    row["initialized"] = control["initialized"] is True
    if not row["static"]:
        return "control"
    if "script_issues" in page or page.get("error") or not row["initialized"]:
        return "javascript"
    return "exact" if page.get("texts") == [test["expected"]] else "output"


def reference(browser, origin, test, row):
    for enabled in (False, True):
        blocked, errors = [], []

        def intercept(route):
            if recovery.permitted(origin, SCRIPT if enabled else None, route.request):
                route.continue_()
            else:
                blocked.append(True)
                route.abort()

        with browser.new_context(java_script_enabled=enabled, service_workers="block",
                                 accept_downloads=False) as context:
            context.set_default_timeout(5000)
            context.route("**/*", intercept)
            page = context.new_page()
            page.on("pageerror", lambda _: errors.append(True))
            url = origin + recovery.PAGE
            response = page.goto(url, timeout=8000)
            if enabled:
                page.wait_for_timeout(80)
            if not response or response.status != 200 or page.url != url or blocked:
                return "navigation"
            texts = page.locator("main").all_text_contents()
            if not enabled:
                row["static"] = texts == ["Wait"] and not errors
                if not row["static"]:
                    return "control"
            else:
                row["initialized"] = not errors and page.locator("main#done").count() == 1
                if not row["initialized"]:
                    return "javascript"
                if texts != [test["expected"]]:
                    return "output"
    return "exact"


def measure(engine, reader, tests):
    expected = [recovery.ROBOTS if reader is native else recovery.PAGE, recovery.PAGE, SCRIPT]
    checks = {}
    for name, test in tests.items():
        row = checks[name] = dict(static=False, initialized=False)
        with recovery.fixture(test) as (origin, trace):
            try:
                result = reader(engine, origin, test, row)
            except Exception:
                # Do not retain browser messages, document contents or local paths.
                result = "adapter"
        if trace != expected:
            result = "requests"
        row.update(result=result, requests=len(trace), passed=result == "exact")
    return checks


def run(args):
    script, css = unpack(args.packages)
    tests = cases(css)
    paths = {"dashdom": args.dashdom.resolve(strict=True)}
    if args.chrome:
        paths["chrome"] = args.chrome.resolve(strict=True)
    hashes = {key: digest(path) for key, path in paths.items()}
    version = subprocess.check_output([paths["dashdom"], "--version"], timeout=15, stderr=subprocess.PIPE)
    versions = {"dashdom": version.decode().strip().removeprefix("dashdom ")}
    resources = {SCRIPT: (200, "text/javascript", script)}
    with patch.dict(recovery.RESOURCES, resources), patch.object(recovery, "CSP", CSP):
        checks = {"dashdom": measure(paths["dashdom"], native, tests)}
        if args.browser:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                for engine in dict.fromkeys(args.browser):
                    with launch(pw, engine, paths.get(engine)) as browser:
                        versions[engine] = browser.version
                        checks[engine] = measure(browser, reference, tests)
    if not all(re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", v) for v in versions.values()):
        raise ValueError("unexpected version")
    if hashes != {key: digest(path) for key, path in paths.items()}:
        raise ValueError("executable changed")
    return dict(mode="service_navigation_loopback", public_corpus_credit=0,
                assets_sha256=PINS, binary_sha256=hashes, versions=versions,
                page_sha256={k: sha256(v["html"].encode()).hexdigest() for k, v in tests.items()},
                expected_sha256={k: sha256(v["expected"].encode()).hexdigest() for k, v in tests.items()},
                checks=checks, passed={k: sum(row["passed"] for row in v.values()) for k, v in checks.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, required=True)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", action="append", choices=ENGINES, default=[])
    parser.add_argument("--chrome", type=Path, help="Executable override for --browser chrome")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.chrome and "chrome" not in args.browser:
        parser.error("supply --browser chrome when using --chrome")
    if args.output.exists():
        parser.error("choose a new output path")
    try:
        result = run(args)
        with args.output.open("x", encoding="utf8", newline="\n") as stream:
            stream.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    except Exception:
        parser.error("check the pinned package, executables, optional Playwright setup and output path")
    print(result["passed"])
    return int(any(count != len(result["page_sha256"]) for count in result["passed"].values()))


if __name__ == "__main__":
    sys.exit(main())
