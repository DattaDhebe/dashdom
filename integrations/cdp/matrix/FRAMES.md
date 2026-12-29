# Playwright child frames

DashDOM's CDP adapter can load bounded same-origin child documents. The
[Python](windows.py) and [Node](windows.mjs) window checks cover frame lookup,
parent and child traversal, the owner element, nested frame locators, a click
inside a frame, navigation and detachment.

For a page with the [window fixture](windows.html), a Python client can use
ordinary Playwright calls.

```python
departures = page.frame_locator("#departures")
await departures.get_by_role("button", name="Reserve").click()
assert await departures.locator("#status").text_content() == "Reserved"
assert await page.locator("#status").text_content() == "Available"
```

## Waiting for a replacement document

When editing a form submits it to the current URL, the address can stay
the same while every child frame changes. Register the navigation listener
before the edit. Wait for the main document to finish loading, then look
up its new child. This example uses the same-URL fixture in the
[frame tests](../test_frames.py).

```python
old = page.frame(name="basket")
async with page.expect_event("framenavigated", predicate=lambda f: f is page.main_frame):
    await page.locator("input").fill("one")
await page.wait_for_load_state()
assert old.is_detached()
assert await page.title() == "Order"
assert await page.frame(name="basket").title() == "Basket"
```

An empty title during navigation is not a reason to submit again. A
second edit can send another POST.

## What loads

The adapter discovers eligible `iframe` elements after a document loads,
after interactions and while observing scheduled document updates. Changes to
an owner's source can detach its old child and create a new one. A removed
frame loses its execution contexts and handles. Each loaded document has its
own URL, title, locators and network events.

| Limit | Scope |
| --- | --- |
| 2 levels below the main document | A child may contain one more level of children |
| 4 active children | Shared across the entire page, including nested frames |
| 8 automatic child starts | Per top-level document, including failed loads |
| 32 owners inspected | First 32 iframes in each document scan, returning up to 4 eligible sources |
| 2,048 bytes for the source and resolved URL, 256 bytes for the name | Longer fields cause the owner to be skipped |

An eligible source is an ordinary HTTP(S) URL with the same scheme, host and
effective port as the parent. Relative URLs resolve against the document's
base URL. Initial discovery skips empty sources, exact self-links, URLs with
queries or redacted components, and owners with `srcdoc`, `sandbox`,
`credentialless` or `csp` attributes. A skipped owner may still appear in
the parent DOM without an attached Playwright frame.

The parent must permit the source under its content security policy.
DashDOM checks `frame-src`, falling back to `child-src` and then `default-src`.
Child responses must allow same-origin embedding under `frame-ancestors`
and any `X-Frame-Options` header. The supported X-Frame-Options value is
`SAMEORIGIN`. A CSP sandbox blocks embedding. The worker's normal address,
resource and script policies still apply. Each child session stays restricted
to its original origin across navigation, redirects and subrequests.

## Isolation and limits

Each child runs in a separate MCP session within its page's worker process.
The parent, siblings and children have independent cookies, local storage,
session storage and JavaScript environments. Sites that rely on shared
authentication, direct cross-frame DOM access or browser-equivalent
communication between windows may fail. A session is a logical boundary
inside the worker process. It does not provide a separate OS sandbox.

Playwright's click protocol uses virtual target points for a resolved element
and its frame ancestors. DashDOM has no graphical layout engine. These checks
do not establish CSS geometry, overlay hit testing or screenshot support.

## Local checks

Run from the repository root after installing the CDP requirements and
Playwright version listed in the [matrix instructions](README.md).

```sh
cargo build --locked
python -B integrations/cdp/test_frames.py --dashdom target/debug/dashdom
python -B integrations/cdp/matrix/run.py target/debug/dashdom --suite windows
```

Use `target/debug/dashdom.exe` on Windows. The tests permit loopback for
their own HTTP fixtures. The [focused tests](../test_frames.py) also check
deferred insertion, keyboard focus, child response attribution, isolated
storage, blocked embedding, redirect restrictions and the frame budgets.
