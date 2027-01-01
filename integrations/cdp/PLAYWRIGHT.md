# Connect Playwright to DashDOM

This experimental local bridge supports a subset of Playwright over the
Chrome DevTools Protocol (CDP). DashDOM loads the page, runs its scripts
with QuickJS and handles interactions. No Chrome installation is required.
The [read-only endpoint](README.md) is a separate program for direct
WebSocket reads with scripts off.

## Version and scope

This guide describes the **development bridge after v2.1.1**. Use the bridge and
worker from the same checkout with Playwright 1.66.1. See the
[v2.1.1 guide](https://github.com/DattaDhebe/dashdom/blob/v2.1.1/integrations/cdp/PLAYWRIGHT.md)
for the previous release. For v1.1.0
behavior, see its [bridge guide](https://github.com/DattaDhebe/dashdom/blob/v1.1.0/integrations/cdp/PLAYWRIGHT.md).
That release already supports independent pages, history, selected locators
and network completions. The frame, popup, filtered markup, redirect,
delayed route, event dispatch and held Shift examples here need the newer
source pair.

The [compatibility matrix](matrix/README.md) checks **117 non-rendering
operations** with unmodified Python and Node clients. In the
[development run](../../docs/results/playwright/README.md), **116 passed in
both clients**. The [earlier development check](../../docs/results/playwright/dashdom-cf23c3d.json)
passed 115. Browse the [results by operation](https://dattadhebe.github.io/dashdom/playwright.html)
for the individual observations.

| Check | What to expect |
| --- | --- |
| `wait.load` | Passes. In the delayed-script fixture, `goto(wait_until="commit")` returns before the load event. The load-state wait observes one event and the completed script marker. |
| `read.all` | Enumerating locators does not grant access to the fixture's protected `data-code` attributes. See [input state and attribute limits](matrix/INPUT-STATE.md). |

The count measures these specific local assertions. It cannot establish
full Playwright support or predict the fraction of websites that work.
The [1.x stability commitment](../../docs/STABILITY.md) covers core CLI
and MCP interfaces. The CDP bridge remains experimental.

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
incoming messages to 512 KiB and closes after 120 seconds without a request.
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

Node clients can use the matching `playwright-core` package and
`await chromium.connectOverCDP(address)`. The [Node example](matrix/smoke.mjs)
uses the same endpoint and browser context model.

Each page runs in a fresh DashDOM worker with independent cookies, storage,
history and locator handles, even for pages in the same Playwright context.
One connection supports up to 32 pages, including pending workers.
Pages progress independently. Commands for the same page run in order.
Closing a page stops its worker. Disconnecting stops the remaining workers.
The command keeps DashDOM's default network policy. The offline tests
explicitly permit loopback for their own fixtures.

The local process mode still has the permissions of the operating system
account running the bridge. For a separate restricted container per page,
replace `--dashdom target/release/dashdom` with `--image <local-image>`.
The image must already be present and include `/usr/local/bin/dashdom`.
Containers start offline. Adding `--public-network` enables Docker bridge
networking with DashDOM's URL checks.

On supported Linux x64 and ARM64 hosts, use the source bridge and pass `--linux-sandbox` together with
`--dashdom` to require the [native worker sandbox](../isolation/README.md#native-linux-sandbox).
The bridge probes the worker before opening its listener. If the sandbox
cannot start, startup fails. This mode keeps DashDOM's network policy and
cannot be combined with `--image`.

On Windows, use `--windows-job` with `--dashdom` to require a separate
[Job Object](../isolation/#native-windows-jobs) for each worker. This
limits memory, CPU time and child processes. The listener probes the
configuration first. File and network permissions remain unchanged.

## Available operations

- Connect with `chromium.connect_over_cdp`. Use the default context or
  `browser.new_context()`. Set `java_script_enabled=False` when creating a
  context for static reads. Create, navigate and close pages.
- `page.goto` reports the final redacted page URL and HTTP status on
  success. DashDOM rejects non-success document responses. For a successful
  GET navigation, follow `response.request.redirected_from` to inspect
  earlier requests and `redirected_to` to move forward again. Redirect
  URLs are redacted. The bridge omits headers and response bodies.
  Transfer sizes and timing fields cannot be used for benchmarks.
- With a v0.8.0 or later worker, `page.go_back()`, `page.go_forward()` and
  `page.reload()` use the tab's [native history](../../docs/SPEC.md#mcp-contract).
  A same-document traversal or an unavailable direction returns `None`.
  A document load returns its response. Reload fetches the current URL
  by GET, preserves forward entries and invalidates old handles. The
  bridge does not replay POST bodies or expose JavaScript history state.
- `page.title()` and `page.evaluate()` support bounded reads. Accepted
  expressions are `document.title`, `document.URL`, `location.href` and
  `document.body.innerText`. Text follows the engine's markup-based
  extraction rules with a 4,000-character body preview. Client code
  is never evaluated. The adapter recognizes Playwright 1.66.1's
  serialized utility calls for these reads. Other versions may differ.
- `page.content()` reads the current, filtered DOM wrapped in `<html>`.
  The worker limits the inner fragment to 32 KiB. Scripts, private
  controls, event handlers and navigation URLs are omitted. An oversized
  fragment fails the read. See [markup and input state](matrix/INPUT-STATE.md).

## Lifecycle and waits

For an explicit document navigation the adapter acknowledges the committed
frame before it finishes loading child frames and reports `domcontentloaded`
and `load` in order. The native worker still runs initial scripts before the
bridge receives the document, so commit timing does not expose HTTP header
arrival. A same-document route change
updates the URL and emits `framenavigated` without a second document load.
The bridge also observes delayed history changes while scheduled tasks
remain. `frameattached` and `framedetached` track child frames. Closing
a page sends `close` for that page and leaves its siblings usable.

Register event listeners before the triggering action. Use
`page.wait_for_url()` for a route change and `locator.wait_for()` or a
retrying assertion for the state the next action requires. Timers and
fetches can continue after `load`, so wait for a page-specific marker when
needed. This example uses the [controls fixture](matrix/controls.html).

```python
page.set_default_timeout(3000)
page.context.set_default_navigation_timeout(8000)
page.locator("#route").click()
page.wait_for_url("**/chosen")
```

Playwright enforces the client timeouts. A timeout does not prove that a
request or action stopped in the worker. Inspect state before retrying.

## Network events

All CDP sessions and frames attached to one page share an ordered queue.
The bridge accepts up to 32 queued commands per page and 64 pending page
operations across the connection. Excess commands receive an error.

Use the regular Playwright event API to wait for JavaScript requests.
Match against a URL without its query string or fragment.

```python
with page.expect_response("**/search") as pending:
    page.get_by_role("button", name="Search").click()
response = pending.value
assert response.status == 200
```

The bridge reports same-origin fetch and XHR **at completion**. It emits
`request`, `response` and `requestfinished` for HTTP responses, including
4xx and 5xx. Transport failures and cancellations emit `request` and
`requestfailed`. The original URL path, method, type and final status
come from the [bounded document log](../../docs/SPEC.md#network-completions).
The bridge checks while tasks remain, with a polling interval up to 250 ms.
It can miss events after a document replacement or more than 64 completions
between reads. Timing, interception, bodies, headers and streaming are
unsupported. Workers without `dashdom_network` report documents only.
Use `request.frame` to identify the originating frame. After a transport
failure `request.response()` returns `None`. An HTTP error still has a response with
`ok` set to false. The [journey checks](matrix/journey.py) exercise these
cases and `response.finished()`.

## Frames and popups

Use `page.frame(name=...)`, `page.frames`, `frame.parent_frame` and
`frame.child_frames` to inspect the tree. Use `frame_locator()` to scope
queries to a child, including a nested child. An owner element stays in
the parent document. Its content can detach when the owner changes or
is removed. Reacquire handles after a navigation or detachment.

The [frame policy](matrix/FRAMES.md) permits eligible same-origin
HTTP(S) sources up to two levels deep, four active children and eight
automatic starts per top-level document. CSP and embedding checks apply.
Each frame gets an independent MCP session inside the page worker.
Cookies, storage and scripts are separate even on the same origin.
Pages that require shared authentication or direct cross-frame scripting
can behave differently.

The following calls use the [window fixture](matrix/windows.html).

```python
departures = page.frame_locator("#departures")
departures.get_by_role("button", name="Reserve").click()
assert departures.locator("#status").text_content() == "Reserved"

with page.expect_popup() as opened:
    page.locator("#receipt").click()
receipt = opened.value
try:
    receipt.wait_for_load_state()
    print(receipt.title())
finally:
    receipt.close()
```

A top-level click can open one same-origin page through an anchor with
`target="_blank"` or a synchronous `window.open` call targeting `_blank`.
The latter accepts empty features, `noopener` or `noreferrer`. Use
`page.expect_popup()` for a specific opener or `context.expect_page()`
for the context. Each popup has a fresh worker and the opener's script
setting. Playwright can associate the pages through `popup.opener()`.
Page scripts get no window handle and see `window.opener === null`.

The bridge allows four live popups per opener, subject to the connection
limit. Background scripts, synthetic event dispatch and nested popups cannot
open another page. Initial popup URLs must be HTTP(S), at most 2,048 bytes,
without a query or redacted components. Navigation, redirects and requests
remain pinned to the original origin. The worker also applies its frame
response checks, so restrictive embedding headers can block a popup. A
blocked popup does not replace the opener. Direct MCP clicks retain
single-tab behavior by default. Opting in to `capture_popup` on
`dashdom_click` returns an eligible `popup_url` without fetching it.

## Native Playwright locators

Use the regular Playwright client with `connect_over_cdp`. No client patches
or browser downloads are needed. This example uses the local test page
in [test_locators.py](test_locators.py) after `page.goto`.

```python
from playwright.sync_api import expect

page.get_by_label("Destination").fill("Kyoto")
page.get_by_role("listbox", name="Size").select_option(["s", "l"])
page.get_by_role("checkbox", name="Notify me").check()
page.get_by_role("button", name="Choose", exact=True).click()
expect(page.get_by_test_id("status")).to_have_text("Kyoto")
```

| Operation | Supported subset |
| --- | --- |
| Locate | DashDOM CSS and [Playwright CSS extensions](SELECTORS.md#playwright-css), bounded [XPath and regular expressions](SELECTORS.md), `get_by_role`, `get_by_label`, `get_by_text`, `get_by_alt_text`, `get_by_title`, `get_by_placeholder` and `get_by_test_id` |
| Narrow | Chaining, `first`, `last`, `nth`, `filter` by text or descendant, `and_` and `or_` |
| Compare | [ARIA snapshot assertions](SELECTORS.md) for page and locator scopes, including names, states and ordered children |
| Read | `count`, `inner_text`, `text_content`, both bulk text methods, filtered `inner_html`, `input_value`, `get_attribute` for exposed metadata and control state checks |
| Inspect | `aria_snapshot` and `aria_snapshot_json` on pages and locators, including `mode="ai"`, `normalize` and direct reads on revision-bound element handles |
| Act | Left `click`, trial click, label activation, `fill`, `clear`, `check`, `uncheck`, `select_option` by value, label or index and named `dispatch_event` |
| Edit | `focus`, `blur`, `select_text`, `press_sequentially`, `press` and the page keyboard's `type`, `insert_text`, `press` and Shift `down` and `up` methods |
| Wait | `wait_for`, strict single-match checks and selected `expect` assertions including attachment, visibility, focus, count, text, checked state, role, accessible name and description, attributes, classes, values, title and URL |

Text editing uses the live focus and selection. To replace selected text
and then append characters using the page's keyboard handlers, run the
following calls on a text field.

```python
field = page.get_by_label("Destination")
field.focus()
expect(field).to_be_focused()
field.select_text()
page.keyboard.insert_text("Kyoto")
field.press_sequentially(" Station")
expect(field).to_have_value("Kyoto Station")
field.blur()
```

The keyboard supports printable input, Enter, Space, Tab, Shift+Tab,
Escape, arrow keys, Backspace, Delete and Control+A or Meta+A to select
all text in a field. Insertion uses the input-event path. Each typed
printable US keyboard character sends a complete keypress. Playwright
uses insertion for characters outside its keyboard layout. Scripts can
cancel edits or move focus. On a focused control, use
`page.keyboard.down("Shift")` and release with `page.keyboard.up("Shift")`
in a `finally` block. Left and right Shift are tracked separately.
Other held keys, arbitrary modifier combinations, clipboard access and a
full input method editor are outside this subset.

Use `locator.dispatch_event("station")` to send a plain synthetic event
to a current, visible, enabled control. Names start with an ASCII letter
and allow up to 64 characters from `[A-Za-z0-9_.:-]`. The event bubbles,
is cancelable and composed, and is untrusted. The bridge accepts these
three options only when true. Custom payloads are unsupported. Dispatch
does not move focus or grant popup activation. Page handlers can still
send requests.

`normalize()` prefers a unique test ID, ID or name in the current
document. If none qualifies, it uses the element tag and position.
Position-based locators can match a different element after a DOM change.

Use a fresh AI snapshot to identify an element by reference. This example
reads a heading from the same fixture. Browser actions can change the
revision and invalidate references and element handles.

```python
tree = page.locator("main").aria_snapshot_json(mode="ai")
heading = next(item for item in tree[0]["children"] if item["role"] == "heading")
print(page.locator("aria-ref=" + heading["ref"]).inner_text())
```

Snapshots include visible semantic elements, control states and text
leaves. They omit layout boxes, child frames and some mixed text around
inline elements. Snapshot depth defaults to 32 and can be reduced.
Use `locator.evaluate("el => el.textContent")` or
`locator.evaluate_all("rows => rows.map(el => el.id)")` for simple
property reads. The grammar accepts a single property or a literal
`getAttribute` name, plus `length` or a one-property `map` for lists.
`expect(field).to_have_js_property("readOnly", True)` uses the same
bounded properties, including text, tag, ID, class and exposed control
values. The bridge never runs arbitrary JavaScript from these calls.

The adapter decodes Playwright 1.66.1's serialized locator requests. It
doesn't execute injected client scripts. Each new evaluation queries the
live document. A scan shares one revision across its pages and sends
the same revision with the action, so changes can invalidate a target.
CSS and XPath scans stop at 1,000 elements. Role, text, label, placeholder,
title, alt text and test ID locators filter batches of up to 100 elements,
retaining at most 1,000 candidates. A narrow query can reach a control
past the first 1,000 nodes. An `or_()` union removes duplicates and keeps
document order. The evaluation shares a limit of 32 extraction calls.
Selectors allow up to 20 parts with three levels of nesting. Playwright
CSS can combine text, visibility and positional filters. For example,
`page.locator('ul:has(> li:text("Kyoto")) > li:visible')` selects visible
items in lists with a direct item matching Kyoto. Use a matching source
worker for `:text-is()` on elements containing nested markup.
Each page retains at most 256 locator handles and 4 MiB of serialized
handle data. `element_handles()` accepts up to 100 matches at a time.
Text reads are bounded to 4,000 characters per element. Private fields
such as password values are excluded. Prefer narrow CSS selectors on
large pages.

Roles, labels, visibility and controls follow DashDOM's markup model.
`text_content()` includes hidden text while `inner_text()` omits hidden
descendants and collapses ordinary whitespace. Both exclude script and
private content. [Locator reads](SELECTORS.md#live-text-and-markup) explain the
limits on markup, attributes and edited values. The pointer handshake
maps a temporary virtual point to the resolved control. Its coordinates
have no visual meaning. CSS hit testing, independent mouse movement,
forced clicks, dragging, closed-root traversal and arbitrary locator callbacks are
outside this subset. Pin the client version above because Playwright's
internal call format can change.

## Open components in development

The [paired checks and packaging instructions](../../docs/results/launch/playwright/)
cover scripted and declarative open roots, control discovery, typing,
filling, clicking, scoped XPath and post-removal reads. The [selector
guide](SELECTORS.md) explains boundaries. Tab order stays within the
current physical tree. Slotted layout, cross-root keyboard ordering and
delegated focus remain open. The 20 checks are separate from the 117.

## Direct DashDOM operations

For paged extraction and semantic interactions, use Playwright's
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
| `DashDOM.interact` | Use `action` with `focus`, `blur`, `select_text`, `type`, `insert_text`, `backspace`, `delete`, `shift_down`, `shift_up` or `dispatch_event`. Focus and dispatch require a target. Other actions can use current focus. |
| `DashDOM.back`, `DashDOM.forward` | Traverse tab history. Crossing documents may issue a GET. |

Include `text` for `type` (1,024 bytes without newlines), `insert_text`
(65,536 bytes) or `dispatch_event` (the event name). Shift actions
accept `ShiftLeft` or `ShiftRight` in `text` and default to `ShiftLeft`.

To activate one button on the loaded page, read the latest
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

Arbitrary client JavaScript, file operations, screenshots, network
interception, browser discovery and cookie or storage export are
unsupported. Viewport, media and download
initialization messages do not enable rendering or downloads.

## Verify locally or in CI

```sh
python -B integrations/cdp/test_playwright.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_locators.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_actions.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_selectors.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_element_reads.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_frames.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_popups.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_bridge.py --dashdom target/release/dashdom -v
```

These suites use local fixtures. They cover navigation and network events,
locator limits, input state, keyboard and event delivery, frame policies,
popup isolation and worker cleanup. The last command tests the separate
read-only endpoint. DashDOM is the only browser binary required.

Follow the [paired matrix instructions](matrix/README.md) for the matching
Node test dependencies, per-operation results and optional Chromium
reference run. The full comparison includes the two known gaps above.
