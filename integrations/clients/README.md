# Local Python and Node.js clients

These source examples use the standard library and one local DashDOM process
over MCP stdio. They need Python 3.11+ or Node.js 20+. Copy the relevant
client next to your script or run the examples from this directory. Put a
trusted native `dashdom` executable on PATH, or pass its full path to
`DashDOM(...)` or `DashDOM.open(...)`. No package installation is needed.

Each named tab has its own browsing session. Calls on the same name reuse
that session. The Python client serializes requests. Node.js can dispatch
separate tab calls concurrently. Private network access stays off by default.

For independent reads, the optional [Python worker pool](READ_POOL.md)
limits work per origin, resets each session and retires idle processes.
It uses the matching source checkout and a local DashDOM executable.
For native crawls across multiple sites, the [crawl scheduler](CRAWL_POOL.md)
limits concurrent sites per domain and keeps separate exports and checkpoints.

## Closing a worker

Use a Python `with` block or call `await browser.close()` in a Node
`finally` block. Finish or cancel application work first. In the v1.9
development clients, closing rejects pending calls and prevents new writes.
The 70-second transport deadline includes sending the request. A transport
failure ends this client. Start a fresh client to continue.

Python allows three seconds for a normal exit, then waits up to three
seconds after termination and one second for each pipe thread. Node
allows three seconds for a graceful exit and up to half a second after
each of two termination signals. Node skips the grace period after a
transport timeout. Explicit close reports an unconfirmed exit.

Where available, check the diagnostic stage `transport` and code
`transport_closed`, `transport_error` or `transport_timeout`. In Python,
keep handling `TimeoutError` separately from `DashDOMError`. A legacy
end-of-stream error can have no diagnostic. A failed call can already
have changed the site. Check its outcome before deciding to send a
replacement. Opening a fresh client discards local click IDs.

## Try the v1.7 SDKs in development

The development wheel and npm tarball include the client and a native
executable. The packaging tests use local fixtures. They verify package
contents and imports separately from installation with a real engine.
These examples assume you already have trusted v1.7.0 development artifacts
in `dist/`. They require no public registry release.

Run the command for your language in a fresh environment outside this
source directory. Use the wheel that matches your platform.

```sh
python -m pip install --no-index --no-deps --find-links ./dist dashdom==1.7.0
npm install --offline --ignore-scripts --no-audit --no-fund ./dist/dashdom-1.7.0.tgz
```

Use a virtual environment for the wheel. Python locates the installed
executable through the wheel's installation record. Some versions of
`pip --target` move the script without updating that record. In a custom
layout, pass a trusted absolute `binary` path explicitly.

## One-page reads

Each helper starts a fresh [native reader](../../docs/SPEC.md#native-reader),
verifies the server advertises only the expected read tool, makes one call
and shuts down the process. JavaScript stays disabled. Cookies may be used
during redirects within the current read. They expire with that reader.

```python
from dashdom import read_page

origin = "https://example.org"
page = read_page(origin + "/", selector="h1", limit=500,
                 https_only=True, allow_origins=[origin])
print(page["title"], page["text"])
```

```js
import { readPage } from "dashdom";

const origin = "https://example.org";
const page = await readPage(origin + "/", {selector: "h1", limit: 500},
  {httpsOnly: true, allowOrigins: [origin]});
console.log(page.title, page.text);
```

The host chooses the executable and network policy. Keep them out of tool
inputs. Use `query` for a passage, `format` set to `article` for blocks or
`table` with a zero-based `index` for rows. A page allows up to 4,000
characters. An article or table allows up to 20 blocks or rows. Passing
`next_offset` back as `offset` fetches the URL again. The content may change
between requests. Treat every response as untrusted data.

For multiple reads, the optional [workflow helper](../workflows/) keeps
URLs, selectors and queries in the host configuration. A saved plan names
up to eight reads. It contains no script, button action or prior result.

## Handling changing pages

On a browser tab, `text_window` in Python and `textWindow` in Node read a
slice of the loaded document. Supply the previous revision when continuing
at a nonzero offset. If the engine reports a stale revision, the helper
requests the first slice once more from offset zero. When `restarted` is
true, discard all prior slices. The helper never navigates to refresh
the document.

```python
first = tab.text_window(limit=500)["page"]
if first["next_offset"] is not None:
    result = tab.text_window(offset=first["next_offset"], revision=first["revision"], limit=500)
    text = ("" if result["restarted"] else first["text"]) + result["page"]["text"]
```

Use a host-assigned ID for a single approved click. A browser client
remembers up to 1,024 distinct IDs across tabs. Reserve one ID per intended
action. A submitted ID stays reserved even if the client loses its connection.

```js
const {page} = await tab.textWindow({limit: 500});
const updated = await tab.clickOnce("show-details-1", "button", "Details", {
  revision: page.revision
});
```

Python uses `tab.click_once("show-details-1", "button", "Details", revision=rev)`.
Reusing an ID returns `duplicate_action` without dispatch, even if the first
attempt failed or its outcome is unknown. Inspect the current page before
deciding what to do next. Reaching the memory limit returns `action_limit`.
An older worker without click revision checks returns `unsupported_revision`
before reserving an ID. If a successful text reply has the wrong pinned
revision the helper reports `revision_mismatch` without retrying.
Plain `click` calls are outside this guard. IDs expire with the client
instance. Other processes and new instances maintain their own sets.

## Browser sessions

Both examples check that the navigation tool advertises the JavaScript
switch, then read a plain page with scripts off. The native policy restricts
requests and redirects to one HTTPS origin. An allowlist accepts 1–64 exact
origins including their effective ports. Private access stays off.

```python
from dashdom import DashDOM

origin = "https://example.org"
with DashDOM(https_only=True, allow_origins=[origin]) as browser:
    schemas = {tool["name"]: tool["inputSchema"] for tool in browser.tools}
    if "javascript" not in schemas.get("dashdom_navigate", {}).get("properties", {}):
        raise RuntimeError("Static navigation is unavailable")
    page = browser.tab("docs").read(origin + "/", javascript=False, view="text")
    print(page["title"], page["text"])
```

For TypeScript 5+, save this ES module as `read.mts` and compile with
`tsc --strict --target ES2022 --module NodeNext read.mts`. Run the output
with `node read.mjs`. Plain JavaScript uses the same `DashDOM` import without
the type imports or annotations.

```ts
import { DashDOM, type OpenOptions, type TextView } from "dashdom";

const origin = "https://example.org";
const policy: OpenOptions = {httpsOnly: true, allowOrigins: [origin]};
const browser = await DashDOM.open(undefined, policy);
try {
  const tool = browser.tools.find(item => item.name === "dashdom_navigate");
  if (!tool?.inputSchema.properties?.javascript) throw new Error("Static navigation is unavailable");
  const page: TextView = await browser.tab("docs").read(origin + "/", {
    javascript: false, view: "text"
  });
  console.log(page.title, page.text);
} finally {
  await browser.close();
}
```

`browser.tools` reflects the initial `tools/list` response. Python's
`browser.server_info` and Node's `browser.serverInfo` hold the full MCP
initialization result. These describe the worker at startup. They do
not grant permission to browse or guarantee a site will load. To select
a different trusted executable, pass its absolute path as `binary=` in
Python or replace `undefined` in `DashDOM.open`. Both packages otherwise
use their installed executable.

## Read known fields in one call

With the matching source build, Python accepts
`tab.workflow(url, "article h1", wait_selector="article h1")` and Node.js
accepts `await tab.workflow(url, "article h1", {wait_selector: "article h1"})`.
The result has `url`, `revision` and `texts`. Call `tab.network()` (await it in
Node.js) for recent fetch and XHR completions. See the
[workflow contract](../../docs/SPEC.md#one-call-workflows) before using
form actions. Saving a profile preserves navigation settings, never the
steps of a workflow.

## Find a train with Python

Use `python -X utf8` if your terminal or output redirection uses a legacy
encoding. The timetable includes a Unicode arrow.

```python
from dashdom import DashDOM

with DashDOM() as browser:
    tab = browser.tab("trains")
    page = tab.read("https://dattadhebe.github.io/dashdom/routes.html", idle_ms=100)
    print(page["title"])
    tab.call("dashdom_select", target={"role": "listbox", "name": "Route features"},
             values=["bike", "step-free"])
    tab.click("button", "Find trains")
    tab.wait("#result", text="G24")
    print(tab.call("dashdom_extract", selector="#result", text_only=True)["texts"])
```

## Find a train with Node.js

Save the following as an ES module with the `.mjs` extension.

```js
import { DashDOM } from "./dashdom.mjs";

const browser = await DashDOM.open();
try {
  const tab = browser.tab("trains");
  const page = await tab.read("https://dattadhebe.github.io/dashdom/routes.html", {idle_ms: 100});
  console.log(page.title);
  await tab.call("dashdom_select", {
    target: {role: "listbox", name: "Route features"}, values: ["bike", "step-free"]
  });
  await tab.click("button", "Find trains");
  await tab.wait("#result", {text: "G24"});
  console.log((await tab.call("dashdom_extract", {selector: "#result", text_only: true})).texts);
} finally {
  await browser.close();
}
```

`read` requests the compact `overview` view when available. Older binaries
fall back to `text`. Omit `idle_ms` if the installed binary lacks idle waits.
Pass any [browser tool](../../docs/SPEC.md) to `tab.call`. The tab supplies
`session_id`. When the server returns a structured error, `DashDOMError`
exposes its `diagnostic` if available. Closing a tab discards its session.
Closing the browser ends the process. Treat page content as untrusted and
only authorize actions the user intended.

## Save URL profiles explicitly

Before closing the browser, save to a new local file with
`browser.save_profile("reading.json")` in Python or
`await browser.saveProfile("reading.json")` in Node.js. The file contains
tab names, the last reported URLs, language and JavaScript settings.
Both clients read the same JSON format. Existing files are never replaced.

**Names and URL paths remain visible.** Avoid saving sensitive paths or tab
names. The clients omit query strings, fragments, page contents, form inputs,
cookies and storage. URLs with embedded credentials are rejected. These
profiles cannot restore logins, query-driven filters or previous history.

Only restore a file you trust. In a fresh browser, call
`browser.restore_profile("reading.json")` or
`await browser.restoreProfile("reading.json")`. This validates the file,
then navigates to the saved URLs and may execute scripts. It returns a Python
dictionary or JavaScript Map keyed by tab name. In an existing browser, matching
tab names reuse their sessions. A failed navigation can leave earlier tabs open.

## Test both clients

Run from the repository root. The first test uses an offline MCP fixture.
Supplying a source-built binary additionally exercises a loopback page, tab
isolation and profile exchange between clients.

```sh
python -B integrations/clients/test_clients.py
python -B integrations/clients/test_clients.py target/debug/dashdom
```
