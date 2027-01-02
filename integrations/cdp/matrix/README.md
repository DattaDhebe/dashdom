# Playwright over CDP compatibility matrix

[Version 1](v1.tsv) defines **117 non-rendering operations**. The v1.4
development bridge passed **116** in both clients. The
[v1.2.0 development run](../../../docs/results/playwright/dashdom-cf23c3d.json)
passed 115. Inspect the
[searchable matrix](https://dattadhebe.github.io/dashdom/playwright.html)
and [build details and failures](../../../docs/results/playwright/).

The [launch run](../../../docs/results/launch/playwright/) retests the same
117 operations and tracks 20 distinct [component checks](../test_shadow.py)
separately. Python and Node both use the unmodified public clients.

## Scope and evidence

Both clients use Playwright 1.66.1 and the [experimental bridge](../PLAYWRIGHT.md).
One operation counts once across languages. Options, individual keys, fixture
sizes, positive and negative examples, and repeated calls do not earn extra
entries. Lifecycle events have separate entries because each delivers a
different signal. Repeated convenience wrappers for equivalent page and
locator actions are excluded.

| Group | Operations | Intended observation |
| --- | ---: | --- |
| Session | 7 | Connection, contexts, independent pages and cleanup |
| Navigation | 8 | Response, history, URL, title and live content |
| Locator | 15 | Role, label, text, scope, combinations and positions |
| Read | 16 | Attribute presence, live controls, ordered collections and semantics |
| Action | 10 | Form edits, selection, focus and event delivery |
| Keyboard | 7 | Focus order, key sequences, held keys and text insertion |
| Wait | 6 | Delayed attachment, navigation, events and timeouts |
| Lifecycle | 6 | Document readiness, frame events and close |
| Frame | 10 | Same-origin frame trees, nested scopes and removal |
| Popup | 4 | New pages, opener identity and close behavior |
| Network | 10 | Requests, responses, completion, redirects and failure |
| Assertion | 18 | Retrying assertions on changing text, controls, accessibility and page state |

The scope excludes screenshots, PDF, video, geometry, computed CSS, pixel
visibility, pointer targeting, viewport intersection and device emulation.
Text checks use plain markup and the HTML hidden attribute. Actions test
semantic state changes or event delivery. Keep privacy restrictions in place
when recording differences, including metadata the bridge intentionally omits.

Both clients run five groups against shared local pages and expected values.
The [smoke checks](expected.json) exercise 26 basics, [elements](elements.json)
adds 37 locator and assertion checks, [controls](controls.json) covers 17
actions and waits, [journey](journey.json) covers 18 navigation and
network operations and [windows](windows.json) checks 19 page and frame
behaviors. See [input state](INPUT-STATE.md) and [frame limits](FRAMES.md).

- `pass` means the observed value matched that operation's expected value.
- `fail` records a completed call with a different result.
- `client-error` records a rejected read for which the rest of the sequence
  could safely continue.
- `incomplete_clients` identifies clients that did not finish. No results
  are inferred for those clients. Error classes omit private endpoint details.
- `untested` lists operations missing observations from one or both clients.

An operation is a parity candidate only after both clients pass its assertion.
Compare a complete matrix only after every row has evidence on both clients.
The 90% target needs 106 paired passes. These checks measure automation APIs.
For website results see the [separate public reads](../../../docs/results/web-reads/).

## Run locally

The offline validator needs Python 3.11+ and its standard library. Run from
the repository root.

```sh
python -B integrations/cdp/matrix/validate.py
```

Validation checks the frozen UTF-8 manifest digest with normalized line
endings, group sizes, uniqueness of each language's operation and assertion,
and the shared expectation IDs in both clients. It executes no browser calls.
Add runnable cases by extending the shared expectations and both clients.
Use a new versioned manifest for changes to the operation list or assertions.

Use Python 3.11 or later and Node.js for the paired run. The shell example
uses a repository-local npm prefix. In PowerShell set
`$env:DASHDOM_PLAYWRIGHT_TEST="$PWD\target\playwright-matrix\node_modules\@playwright\test"`
and append `.exe` to the executable path.

```sh
cargo build --locked --release
python -m pip install -r integrations/cdp/requirements.txt playwright==1.66.1
npm install --prefix target/playwright-matrix --ignore-scripts --no-audit --no-fund --no-save --no-package-lock @playwright/test@1.66.1
export DASHDOM_PLAYWRIGHT_TEST="$PWD/target/playwright-matrix/node_modules/@playwright/test"
python -B integrations/cdp/matrix/run.py target/release/dashdom --baseline docs/results/playwright/dashdom.json > target/matrix.json
python -B integrations/cdp/matrix/results.py target/matrix.json --require-target
```

[Python](smoke.py) uses the async API. [Node](smoke.mjs) uses the matching
public `playwright-core` client and bundled Node executable. The
[assertion suite](element-runner.mjs) uses the matching Playwright Test
client in a temporary spec. Both bindings share Playwright driver code.

[The runner](run.py) starts each client in turn with a fresh bridge and
loopback fixture. Only this test configuration permits private-network access.
Use a trusted binary and fixture. The Node client receives the private
endpoint over stdin. No live websites are contacted. JSON goes to stdout.
Without `--baseline` the command exits nonzero on any mismatch, client error
or incomplete run. With the checked-in baseline, every prior pass must still
pass on its client, every row needs both results and the target must hold.
Use `--suite journey` for a partial diagnostic run without a baseline.

To test a reference browser, substitute its local Chromium executable for
the DashDOM binary and use `--chromium` in place of `--baseline FILE`.
The runner uses a fresh temporary profile, an ephemeral loopback debugging
port and the same observations. The latest paired run matched the
[earlier Chrome reference](../../../docs/results/playwright/chromium-cf23c3d.json).
Preserve prior runs when updating either engine and identify the exact
worker build and bridge revision separately. Save complete JSON runs as `docs/results/playwright/{dashdom,chromium}.json`, document the
builds and run `python -B integrations/cdp/matrix/render.py`. The generator
rejects missing evidence and requires all 117 reference checks to pass.

## Existing tests at baseline

The following inventory describes test intent. It assigns no matrix results.

| Existing suite | Test methods | Coverage |
| --- | ---: | --- |
| [test_playwright.py](../test_playwright.py) | 12 | CDP setup, queues, history, document lifecycle, request completion, policy and unsupported calls |
| [test_locators.py](../test_locators.py) | 18 | Native locators, accessibility, assertions, forms, scoped handles, delayed updates, pagination and bounds |
| [test_actions.py](../test_actions.py) | 4 | Focus, keyboard edits, normalization, revision safety and worker modes |
| [test_selectors.py](../test_selectors.py) | 11 | CSS, XPath, regular expressions, template content and rejection limits |
| [test_bridge.py](../test_bridge.py) | 4 | Separate read-only WebSocket endpoint, outside the Playwright matrix |

The existing [Node client tests](../../clients/test_clients.mjs),
[MCP example](../../../examples/mcp-client/check.mjs) and
[isolation SDK check](../../isolation/check_sdk.mjs) exercise MCP.
The prior CDP directory contained Python tests only. The new Node smoke
client uses `chromium.connectOverCDP` directly.
