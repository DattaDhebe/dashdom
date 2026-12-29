"""Identical click probes and reference-browser checks for the SPA fixtures."""

from pathlib import Path


MISSING = "/lazy-unavailable.mjs"
FALLBACK = "/lazy-fallback.mjs"
OUTPUT = "#route-events"
TRACE = "window1 document1 capture2 target2 document3 window3 rejected recovered"

# Attach to the first real framework button when the click reaches the window.
# The route's own click handler still has to complete the in-app navigation.
PROBE = b"""<script>
(() => {
    const trace = [];
    const record = name => function(event) {
        if (event.currentTarget !== this) trace.push("wrong receiver");
        trace.push(name + event.eventPhase);
    };
    const capture = {capture:true, once:true};
    window.addEventListener("click", function(event) {
        record("window").call(window, event);
        event.target.addEventListener("click", record("target"), {once:true});
        event.target.addEventListener("click", record("capture"), capture);
    }, capture);
    document.addEventListener("click", record("document"), capture);
    document.addEventListener("click", record("document"), {once:true});
    window.addEventListener("click", async function(event) {
        record("window").call(window, event);
        try {
            await import("/lazy-unavailable.mjs");
            trace.push("unexpected success");
        } catch {
            trace.push("rejected");
            const fallback = await import("/lazy-fallback.mjs");
            trace.push(fallback.status);
        }
        const output = document.createElement("output");
        output.id = "route-events";
        output.textContent = trace.join(" ");
        document.body.appendChild(output);
    }, {once:true});
})();
</script>"""


def instrument(routes):
    mime, html = routes["/"]
    before, close, after = html.partition(b"</body>")
    routes["/"] = (mime, before + PROBE + close + after)
    routes[FALLBACK] = ("text/javascript", b'export const status = "recovered";')


def verify_requests(paths):
    attempts = [path for path in paths if path in (MISSING, FALLBACK)]
    if paths.count("/") != 1 or attempts != [MISSING, FALLBACK]:
        raise RuntimeError(f"expected one document, one failed import and one fallback, got {paths}")


def check_trace(client):
    client.call("dashdom_wait", selector=OUTPUT, timeout_ms=5000)
    actual = client.call("dashdom_extract", selector=OUTPUT, text_only=True)["texts"]
    if actual != [TRACE]:
        raise RuntimeError(f"expected event sequence {TRACE!r}, received {actual}")


def add_reference_flags(parser):
    parser.add_argument("--edge", dest="browsers", action="append_const", const="edge",
                        help="Also check in installed Edge using Python Playwright")
    parser.add_argument("--browser", dest="browsers", action="append", choices=("edge", "chrome", "firefox"),
                        help="Compare with this Playwright browser. Repeat to test multiple browsers.")
    parser.add_argument("--chrome", type=Path, help="Chrome executable for --browser chrome")


def reference(args, name, url, requests, steps, verify_step=None):
    """Replay the same user actions. Require the expected output independently."""
    if not args.browsers:
        return
    from playwright.sync_api import sync_playwright
    with sync_playwright() as api:
        for engine in dict.fromkeys(args.browsers):
            if engine == "firefox":
                browser = api.firefox.launch()
            else:
                options = {"channel": "msedge" if engine == "edge" else "chrome"}
                if engine == "chrome" and args.chrome:
                    options = {"executable_path": str(args.chrome.resolve(strict=True))}
                browser = api.chromium.launch(chromium_sandbox=True, **options)
            try:
                page = browser.new_page(service_workers="block")
                page.set_default_timeout(8000)
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url)
                           else route.abort())
                page.goto(url)
                for action, target, title in steps:
                    if action == "back":
                        page.go_back()
                    elif action == "forward":
                        page.go_forward()
                    elif action:
                        page.get_by_role("button", name=action, exact=True).click()
                    page.get_by_role("heading", name=title, exact=True).wait_for()
                    if page.url != target:
                        raise RuntimeError(f"{engine} expected {target}, got {page.url}")
                    if verify_step:
                        verify_step(page, action, title)
                    if action:
                        actual = page.locator(OUTPUT).text_content()
                        if actual != TRACE:
                            raise RuntimeError(f"{engine} expected {TRACE!r}, received {actual!r}")
                verify_requests(requests)
                print(f"{name} {engine} {browser.version} passed navigation and event trace {TRACE}")
            finally:
                browser.close()
                requests.clear()
