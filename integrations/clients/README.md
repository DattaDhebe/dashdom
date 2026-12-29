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
