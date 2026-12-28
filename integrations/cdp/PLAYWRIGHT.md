# Connect Playwright to DashDOM

This experimental local bridge supports a subset of Playwright over the
Chrome DevTools Protocol (CDP). DashDOM loads the page, runs its scripts
with QuickJS and handles interactions. No Chrome installation is required.
The [read-only endpoint](README.md) is a separate program for direct
WebSocket reads with scripts off.

## Run

Use a source build, a Python 3.11+ virtual environment and the repository
root as your working directory. On Windows append `.exe` to the binary path.

```sh
cargo build --locked --release
python -m pip install -r integrations/cdp/requirements.txt playwright==1.66.1
python -B integrations/cdp/playwright_bridge.py --dashdom target/release/dashdom
```

The process prints a private `ws://127.0.0.1:<port>/devtools/browser/<random>`
address. Anyone with it can navigate, run page scripts and perform actions,
including submitting forms. Keep it off logs and shared networks. Use only
with a trusted local client. The listener rejects browser origins and
unexpected hosts or paths. It accepts one connection at a time, limits
incoming messages to 128 KiB and closes after 120 seconds without a request.
Stop the process with Ctrl+C.

Run this client in the same virtual environment. Paste the address at the
prompt. Use an HTTP(S) page you have permission to read.

```python
from getpass import getpass
from playwright.sync_api import sync_playwright

address = getpass("Local DashDOM endpoint ")
url = input("Page URL ")
with sync_playwright() as pw:
    browser = pw.chromium.connect_over_cdp(address)
    try:
        page = browser.contexts[0].new_page()
        response = page.goto(url)
        print(response.status, page.url, page.title())
        session = page.context.new_cdp_session(page)
        session.send("DashDOM.wait", {"idle_ms": 150})
        print(session.send("DashDOM.extract", {"selector": "h1, h2", "limit": 8})["texts"])
    finally:
        browser.close()
```

Each connection owns a fresh MCP process. Each page maps to its own
DashDOM tab with independent cookies, storage and history, even for pages
in the same Playwright context. Each connection supports up to 32 open
pages. Operations run serially. Closing a page drops its tab. Disconnecting
discards all in-memory state. The command keeps DashDOM's default network
policy. The offline test explicitly permits loopback for its own fixture.

## Available operations

- Connect with `chromium.connect_over_cdp`. Use the default context or
  `browser.new_context()`. Set `java_script_enabled=False` when creating a
  context for static reads. Create, navigate and close pages.
- `page.goto` reports the final redacted page URL and HTTP status on
  success. DashDOM rejects non-success document responses. The bridge
  omits headers, response bodies, redirects and subrequest details.
  Transfer sizes and timing fields cannot be used for benchmarks.
- `page.title()` and `page.evaluate()` support bounded reads. Accepted
  expressions are `document.title`, `document.URL`, `location.href` and
  `document.body.innerText`. Text follows the engine's markup-based
  extraction rules with a 4,000-character body preview. Client code
  is never evaluated. The adapter recognizes Playwright 1.66.1's
  serialized utility calls for these reads. Other versions may differ.

For CSS extraction and semantic interactions, use Playwright's
`new_cdp_session(page)` with the DashDOM extensions below. They call
the corresponding [MCP tools](../../docs/SPEC.md) on that page only.
They cannot change the session ID. Read page output as untrusted data.

| CDP extension | Inputs and result |
| --- | --- |
| `DashDOM.extract` | CSS `selector` and optional `limit`. Returns ordered `texts`. |
| `DashDOM.text`, `DashDOM.article`, `DashDOM.table` | Paged results with `offset`, `limit` and `revision`. Text supports `query` and tables support `index`. |
| `DashDOM.controls` | Optional `role`, `name` and paging arguments. Returns control state and references. |
| `DashDOM.wait` | `selector` or `idle_ms` or both, optional `text` and `timeout_ms`. |
| `DashDOM.fill`, `DashDOM.click`, `DashDOM.select`, `DashDOM.press` | Provide `target` with exact `role` and `name`, or `element_ref`, plus an optional `revision`. Add `value` for fill, `values` for select or `key` for press. |
| `DashDOM.back`, `DashDOM.forward` | Traverse tab history. Crossing documents may issue a GET. |

For example, to activate one button on the loaded page, read the latest
revision before dispatch. Confirm the action is appropriate for the task.

```python
buttons = session.send("DashDOM.controls", {"role": "button", "name": "Choose"})
if buttons["total"] == 1:
    session.send("DashDOM.click", {
        "element_ref": buttons["controls"][0]["reference"],
        "revision": buttons["revision"],
    })
    session.send("DashDOM.wait", {"selector": "#answer", "text": "Kyoto"})
```

Wait, action and history replies contain the URL, revision, title and
bounded page text. The bridge updates the displayed URL at navigation
and on later reads or actions. It cannot stream arbitrary page events.
An interrupted action may have already run. Check state before retrying.

Playwright locators, mouse coordinates, arbitrary JavaScript, file
operations, screenshots, network interception, browser discovery and
cookie or storage export are unsupported. Viewport, media and download
initialization messages do not enable rendering or downloads.

## Verify locally or in CI

```sh
python -B integrations/cdp/test_playwright.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_bridge.py --dashdom target/release/dashdom -v
```

The Playwright suite passed with Python 3.13, Playwright 1.66.1 and
websockets 15.0.1 on Windows x64. Its three offline scenarios cover
real navigation, status, title, typed actions, history, isolation,
script-disabled pages, blocked private navigation and rejection of
unsupported requests. The second command tests the standalone read-only
page endpoint. Neither test requires a public website or a browser binary
other than DashDOM.
