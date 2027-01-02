# DashDOM v2.1.1 reference

DashDOM is a Rust browser engine for automation, crawling and AI agents.
QuickJS executes page scripts. The engine exposes the live DOM without
graphical rendering. The `Browser` API, `dashdom navigate` and `dashdom mcp`
share the same engine and [compatibility limits](#engine-and-compatibility).
See the [1.x and 2.x stability policy](STABILITY.md) for the CLI and MCP guarantees
and the [architecture](ARCHITECTURE.md)
for the boundaries between the engine, clients and optional workers.

This reference describes the [v2.1.1 release](INSTALL.md). Use `dashdom --version`
and `dashdom crawl --help` to check a local installation. See the
[upgrade guide](MIGRATION.md#upgrade-to-210) for the new script count
option and changes to module recovery. The [conditional static reads](#conditional-static-navigation-source-build),
[DNS rechecks](#dns-rechecks-source-build) and
[reviewed button observations](CRAWLING.md#one-reviewed-button-source-build)
are opt-in. Earlier versions retain their original defaults.

When several tabs open together in one process, they share the first
successful compilation of the built-in browser APIs. Each tab runs its
own copy in a separate JavaScript runtime. The [upgrade guide](MIGRATION.md#upgrade-to-202)
explains how the crawler waits for its first snapshot.

## Runtime worker defaults (source build)

| Command | Default Tokio worker count |
| --- | --- |
| `dashdom navigate` | Available parallelism, capped at 2 |
| `dashdom mcp` and `dashdom mcp --access reader` | Available parallelism, capped at 8 |
| `dashdom crawl` | Tokio default, with a separate `--concurrency` request limit |
| `dashdom setup`, help and version output | No runtime |

Set `TOKIO_WORKER_THREADS` to a positive integer in the process
environment to override the worker count. This setting controls the
asynchronous runtime. It leaves session limits, page script threads,
network rules and JavaScript deadlines unchanged. See the
[concurrent startup measurements](results/runtime-pools/).

## Native reader

DashDOM v1.7.0 adds `dashdom mcp --access reader`. This
separate MCP server exposes only `dashdom_read`. The [setup command](CLIENTS.md#project-setup)
selects it by default. Existing callers of `dashdom mcp` keep the full
browser contract below. Tool arguments cannot switch profiles.

```json
{"name":"dashdom_read","arguments":{"url":"https://example.org/","selector":"h1","limit":800}}
```

- Supply an HTTP(S) URL up to 8,192 UTF-8 bytes. Avoid credentials and
  sensitive query parameters. The reader rejects recognized sensitive
  parameter names and removes fragments before navigation.
- Select `format` from `page` (default), `article` or `table`. Use
  `language` to request a language. Page reads accept a case-sensitive
  `query` and an optional CSS `selector`. The response includes page
  text, headings, links and up to 20 optional selector matches. Table
  reads accept a zero-based `index`.
- `offset` counts characters, blocks or rows from zero. Page `limit`
  defaults to 4,000 characters and accepts 1 through 4,000. Article and
  table limits default to 10 and accept 1 through 20. Check `limited`
  and `next_offset` before requesting more. Each call reloads the URL.
- Each read uses a fresh browser. No page JavaScript, shared cookie jar,
  storage profile or action tools are available. The server permits four
  simultaneous reads and limits each structured result to 256 KiB before
  MCP adds its text representation. The process network policy still
  applies. The reader shares the server process and provides no OS sandbox.

## MCP contract

See [Connect an AI agent](CLIENTS.md) for host-specific setup, the SDK
example, protocol versions and the single-command alternative.

The local stdio server exposes 22 tools (20 in v0.8.0) through the
[Rust MCP SDK](https://github.com/modelcontextprotocol/rust-sdk)
and newline-framed JSON-RPC. Initialize the connection, send
`notifications/initialized`, and use `tools/list` for exact schemas. Success
returns `structuredContent` plus a JSON text block. Check `isError` before
using a tool result. Protocol and schema errors may arrive as JSON-RPC errors.
No HTTP listener, shell, arbitrary JavaScript evaluation or host file tool
is exposed. Close stdin to stop the process.

All tools take an optional `session_id` of 1–128 ASCII letters, digits, dots,
underscores or hyphens. Omitting it uses `default`. One session represents
one isolated tab. Each tab has its own cookies, storage, page and navigation
history. Operations in a tab serialize. Other tabs can progress during a wait.
The default Rust server keeps these tabs in one OS process. The optional
[isolated stdio server](../integrations/isolation/) routes named sessions
to separate workers. It handles one call at a time across all sessions
and discards a failed worker without automatically repeating the action.

The table summarizes the current tools. See the
[v1.2.1 additions](#v121-additions) for version-specific options.
Check the connected server's `tools/list` schemas before using new
fields or actions.

| Tool | Additional arguments | Result or effect |
| --- | --- | --- |
| `dashdom_workflow` | `url`, `selector`, optional [actions and waits](#one-call-workflows) | Return only the final URL, revision and extracted texts. Available since v0.9.0 |
| `dashdom_network` | Optional `after`, `document_id`, `document_url`, `timing` and `console` | [Recent script requests](#network-completions) for one document |
| `dashdom_navigate` | `url`, optional `language`, `javascript`, `view`, `idle_ms`, `timeout_ms` and [`revalidate`](#conditional-static-navigation-source-build) | Load HTTP(S), run supported scripts by default and return the requested view |
| `dashdom_snapshot` | Optional `structure` | Current snapshot with revision, source URL, HTTP status, title, text, language, direction and controls when present. Optionally add a [tree outline](#inspection-options) |
| `dashdom_text` | Optional `query`, `offset`, `limit`, `revision` | Read the loaded document in sections or find a literal phrase with context. Available since v0.2.0 |
| `dashdom_article` | Optional `offset`, `limit`, `revision` | Read ordered blocks and source links from the main article. Available since v0.3.0 |
| `dashdom_table` | Optional `index`, `offset`, `limit`, `revision` | Read a visible HTML table as column labels and data rows. Available since v0.3.0 |
| `dashdom_controls` | Optional `role`, `name`, `limit`, `offset`, `revision` | Discover native controls by role and computed name with pagination |
| `dashdom_changes` | `since` | Changed controls, removed references and changed text or title since a retained revision |
| `dashdom_extract` | CSS `selector`, optional `limit` from 1 to 100, `text_only` or `locator`. [Locator mode](#locator-records) adds `offset` and `revision` | Source URL and ordered elements or strings. Default limit 20, or 100 for locator records |
| `dashdom_fill` | `element_ref` or `target`, `value`, optional `revision`, `wait_ms`, `view` | Set a field or select an enabled option by value and dispatch input and change |
| `dashdom_select` | `element_ref` or `target`, `values`, optional `revision`, `wait_ms`, `view` | Replace the selection of a native select by value, or clear a multi-select with an empty array |
| `dashdom_press` | `element_ref` or `target`, `key`, optional `revision`, `wait_ms`, `view` | Focus a control and press one key. May submit a form or navigate. Available since v0.4.0 |
| `dashdom_interact` | `action`, optional `element_ref` or `target`, `text`, `revision`, `wait_ms` and `view` | [Focus, blur, select or edit text](#focus-and-text-editing). Focus requires a target. Other actions default to the focused control |
| `dashdom_click` | `element_ref` or `target`, optional `revision`, `wait_ms`, `view` | Dispatch click and run supported default actions including link or form navigation |
| `dashdom_click_link` | `element_ref` | Require a link before activation |
| `dashdom_wait` | `selector` or `idle_ms` or both, optional `text`, `exact`, `view`, `timeout_ms` from 1 to 30000, default 5000 | Return the requested view when all conditions hold. Text requires a selector |
| `dashdom_go_back`, `dashdom_go_forward` | None | Traverse a live route in place or reload a different document using GET |
| `dashdom_history` | Optional `action`, `entry_id` for `go`, optional `revision` for `go` or `reload` | List redacted entries, traverse to an existing ID or reload the current document in place |
| `dashdom_close_page` | None | Stop page work and invalidate references, retaining history and session data |
| `dashdom_close_session` | None | Cancel outstanding operations and discard the tab and its state |

### Conditional static navigation (source build)

`revalidate` defaults to `false`. On an authorized public page, send the
following request twice in the same MCP session. Rust callers can use
`Browser::navigate_static_revalidated(address, language)`.

```json
{"name":"dashdom_navigate","arguments":{"url":"https://example.org/","javascript":false,"revalidate":true,"session_id":"docs"}}
```

Use only for non-sensitive public HTML. The option requires
`javascript: false` and excludes `frame_origin` and `idle_ms`. One tab
can retain a single in-memory response of at most 128 KiB plus bounded
metadata. An eligible repeat at the same URL and language sends an
[If-None-Match](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.2)
GET. A matching [304 response](https://www.rfc-editor.org/rfc/rfc9111.html#section-4.3.4)
with compatible headers creates a new document from the validated body,
with a new revision and effective status 200. A changed 200 response
replaces the prior content. A failed validation never serves stale data.

Only direct 200 responses with a strong ETag, explicit length, plain
`text/html` with optional UTF-8 charset and `Cache-Control: public`
with optional `max-age` qualify. Other cache directives, `Vary`, cookies,
`Last-Modified`, policy headers and unsupported metadata prevent storage.
Private-network mode, frames, query URLs, fragments, redirects, previous
active scripts, forms, scripted requests and crawls never use this slot.
Other document loads and closing the page or session discard it.

### v1.2.1 additions

These options require the v1.2.1 worker. Omit them when targeting
v1.1.0. The new Boolean arguments default to `false`.

#### Shift and named events

`dashdom_interact` accepts three more `action` values.

| Action | Target and `text` | Behavior |
| --- | --- | --- |
| `shift_down`, `shift_up` | Supply a focusable control or use the focused control. Optional `text` selects `ShiftLeft` (default) or `ShiftRight` | Dispatch `keydown` or `keyup`. While either Shift key is held, typing reports `shiftKey`. The characters still come from the supplied text. Release the same side you pressed. |
| `dispatch_event` | Supply an explicit `element_ref` or `target` and the event name in `text` | Dispatch a bubbling, cancelable, composed `Event` to an enabled control. Page handlers can send requests. |

An event name must start with an ASCII letter and contain 1–64 ASCII
letters, digits, dots, underscores, colons or hyphens. The call accepts
no event payload or executable code.

#### Locator attributes and markup

Use either or both options with `dashdom_extract` and `locator` enabled.

```json
{"name":"dashdom_extract","arguments":{"selector":"#results","locator":true,"locator_attribute":"data-state","locator_markup":true}}
```

- `locator_attribute` requests one additional field in `attributes`.
  On a public input, `attributes.value` gives the explicit HTML default
  while `value` gives the live value. An empty `data-*` marker is also
  supported. Its name may contain up to 64 bytes including `data-`,
  with a nonempty suffix of lowercase ASCII letters, digits, underscores
  or hyphens. Sensitive names are rejected. Missing and protected values
  are omitted. `data-state` also allows [specific status words](../integrations/cdp/matrix/INPUT-STATE.md#opt-in-attribute-read)
  outside inputs, textareas, selects and options. The limits are 4 KiB
  per requested attribute and 16 KiB per live input or textarea value.
- `locator_markup` adds `inner_html` to each record. This filtered fragment
  escapes text and selected attributes. It omits scripts, event handlers,
  comments, embedded documents, navigation URLs, private controls and field
  values. A fragment over 32 KiB fails the read. The 384 KiB
  [locator page budget](#locator-records) still applies.

Locator `text` joins descendant text without inserting spaces and
includes hidden notes. For complete records, `inner_text` appears when
excluding descendants with the `hidden` attribute changes the text.
When present, `text_runs` lists direct text runs for exact matching or
is null if there are more than 64 runs. Simple fragment links can carry
both a literal `attributes.href` and a `resolved_href`.

#### Open shadow locators in development

On a worker advertising `locator_shadow`, use
`{"selector":"button","locator":true,"locator_shadow":true}` with
`dashdom_extract`. Each CSS selector runs separately in the document
and its connected open roots. Offset, revision and budgets apply to the
whole scan. Closed roots, detached hosts and template contents stay out.
The response adds `has_open_roots`. A shadow row names its nearest
`shadow_host` and includes host ancestry. Optional `match_text` includes
open-root descendants for text matching. Check `match_truncated` and
`text_truncated` before drawing a conclusion. Ordinary `text` stays local
to the element's own tree.

Use `{"selector":"*","locator":true,"locator_focus":true,"locator_shadow":true}`
to read only the URL, revision and `focused_ref` (null if unavailable).
Omit `locator_shadow` to restrict focus to the document. Focus lookup
rejects pagination, frame discovery, markup and attribute options. Pass
both the opaque reference and revision when acting. Ordinary reads and
targetless MCP edits retain their existing scope.

#### Frame discovery and popup capture

Enable `frame_sources` and `locator` on `dashdom_extract` with the exact
selector `iframe` to discover eligible child documents. Only `session_id`
and `revision` are optional in this scan. Omit pagination, text-only
extraction and the other locator options.

```json
{"name":"dashdom_extract","arguments":{"selector":"iframe","locator":true,"frame_sources":true}}
```

The scan inspects the first 32 iframes without fetching them. It returns
`revision` and up to four `frames` with `reference`, `name` and `url`.
It skips frames with `srcdoc`, `sandbox`, `credentialless` or `csp` and
requires an ordinary `src` allowed by the parent's content policy. Frame
names are limited to 256 bytes.

To load an eligible URL, use a fresh `session_id` and set `frame_origin`
to the parent's HTTP(S) origin on the first `dashdom_navigate`. For
example, given a frame at `https://example.org/help` on the same origin,
send the following call.

```json
{"name":"dashdom_navigate","arguments":{"session_id":"help-frame","url":"https://example.org/help","frame_origin":"https://example.org","view":"summary"}}
```

The origin restriction remains in force for navigations, redirects and
subrequests in that session. Document loads also check `X-Frame-Options`
and CSP `frame-ancestors`. The child has separate cookies, storage and
script state. Close it with `dashdom_close_session` when finished.

Use `capture_popup` on `dashdom_click` to capture a directly clicked
`target="_blank"` link or a synchronous `window.open` during the click.
Only the first attempt is considered. `window.open` returns null. It
must target `_blank` and accepts empty features, `noopener` or `noreferrer`.
The result adds `popup_url` only for an eligible destination when the
original tab stays on the same document. The caller decides whether
to navigate a separate session.

Both frame and popup destinations must be same-origin HTTP(S) URLs of
at most 2,048 bytes, without a query or any data requiring URL redaction.

#### Route changes and document redirects

- On `dashdom_network`, `document_url` set to `true` adds the current
  redacted `document_url` and `document_revision`. This lets callers
  observe a route change even with no new fetch or XHR events. The
  [cursor rules](#network-completions) still apply. The document URL can
  retain ordinary query parameters and fragments.
- On `dashdom_history`, `redirects` set to `true` adds a `redirects` array
  for the current document after `list`, `go` or `reload`. Each hop gives
  the `url` that issued the redirect and its HTTP `status` in request
  order. The trace covers document GETs and excludes form submissions,
  query strings, fragments and raw `Location` headers. The final URL and
  status remain in the [history result](#navigation-history).

### One-call workflows

Use `dashdom_workflow` when the desired fields are known in advance. For a
read, pass just the HTTP(S) URL and extraction selector. This example
adds an action and a readiness condition to a search page.

```json
{
  "name": "dashdom_workflow",
  "arguments": {
    "url": "https://example.org/search",
    "fields": [{"name": "Destination", "value": "Kyoto"}],
    "submit": "Search",
    "wait_selector": "#results li",
    "selector": "#results li a",
    "limit": 10
  }
}
```

The engine validates selectors and limits before loading. It resolves all
requested native textboxes and the optional button by unique accessible
name on the loaded page before the first edit. A cross-origin landing page
cannot receive these actions. Each edit rechecks identity and revision.
Use separate calls for dependent fields that appear only after an edit.
Earlier actions can persist on failure or cancellation. Inspect the
session before repeating anything that could submit data.

The optional `fields` list accepts up to eight distinct names and 65,536
UTF-8 bytes of values in total. Navigation accepts `language` and
`javascript`. After actions, `wait_text` requires `wait_selector`.
`idle_ms` may be used alone or with the selector. The optional
`timeout_ms` applies to this wait only and defaults to 5,000 ms.
The result contains `url`, `revision` and `texts` in document order.
`limit` defaults to 20 and accepts 1–100. The session stays open.

### Network completions

Call `dashdom_network` with no arguments for up to 64 recent same-origin
HTTP(S) fetch and XHR completions. Local [object URL](#blobs-and-object-urls)
reads produce no network event. Continue with the returned `document_id` and
`cursor` as `after`. A replacement document invalidates that cursor.
The result reports `truncated` when older records have rolled off and
`scheduled` while the page still has queued JavaScript tasks, including
timers. An idle network can still have a scheduled timer.

Each event has an increasing `id`, the original `method`, endpoint `url`,
`kind` (`Fetch` or `XHR`), HTTP `status` and `cancelled`. A null status
indicates failure or cancellation. Query strings, fragments, credentials,
headers, bodies and redirect details are omitted. Paths can contain
private data. Endpoints longer than 2,048 bytes after redaction, malformed
or cross-origin targets and requests cancelled before transport are omitted.
The tool never issues a request.

Page scripts can use `AbortController` with `fetch` or call
`XMLHttpRequest.abort()`. Cancellation cannot undo a request already
received by the server.

### Inspection options

The [local inspector](../integrations/devtools/) checks for each v1.8 option
in the MCP input schema. Omit these flags for the original reply shapes.

* On `dashdom_network`, `timing: true` adds `elapsed_us` to the result
  and `start_us` and `duration_us` to each event. Times are monotonic
  microseconds from this document's request log. Compare starts within
  one document. Event IDs follow completion order.
* On the same tool, `console: true` adds `console.entries` and
  `console.dropped`. The buffer holds the latest 64 calls to `log`, `info`,
  `warn`, `error` and `debug`. Each entry has a document-local `id`,
  `level` and argument count `argc`. Arguments stay in the page.
  The request cursor does not filter console calls.
* On `dashdom_snapshot`, `structure: true` adds `structure.nodes` and
  `structure.truncated` to the full reply. Each light DOM node has a fixed
  `tag` or `other` and a zero-based `parent` index, null at the root.
  Positions describe this snapshot only. Traversal stops at 128 elements,
  32 levels or 4,096 child visits. The outline omits text, attributes,
  scripts, styles, templates, fallback noscript content and field internals.
  The surrounding snapshot still includes page data.

### Navigation history

Call `dashdom_history` with no arguments to list up to 50 entries in the
active tab. The result includes `current_index` (zero based), `entries`
with stable `id` and redacted `url` fields, the current `url`, `status`,
`revision` and `document_id`. Script state stays private. IDs distinguish
entries even when their URLs are identical. Use IDs only in the same tab.

Send `{"action":"go","entry_id":ID}` with the numeric ID from the list.
Traversing to the current entry does nothing. A new branch drops forward
entries. `{"action":"reload"}` performs a checked GET of the stored URL
and keeps the history position. It never resubmits a POST. A new document
invalidates old element handles. Add the observed `revision` to reject
actions on a changed page. The tool requires an open page.

Scripts can use `new Option(text, value, defaultSelected, selected)`,
`select.add(option, before)`, `select.remove(index)` and the live
`select.options` collection. Its indexed reads, `item`, `namedItem`,
`length`, `add` and `remove` follow DOM order. The list is bounded
to 4,096 items. This subset omits indexed assignment and full browser
collection semantics. Options participate in the same selection and
form submission logic as options in the original HTML.

A snapshot includes up to 100 controls, 4,000 body characters, 512 title
characters and up to 20 enabled options per select. CSS extraction can also
locate controls outside the snapshot. Keep each reference opaque. Node
identity survives reordering. Detached nodes, references from other tabs
and references from earlier documents are rejected. Changes compare up to
eight distinct recently returned snapshots in the current document. An
unknown revision requires a new snapshot. There is no full mutation log.

### Page readiness and diagnostics (source build)

The default navigation returns after initial script processing. Pass
`idle_ms` to `dashdom_navigate` or `dashdom_wait`, or `--idle-ms` to
`navigate`, to wait until the document revision stops changing and
network requests, dynamic module loads and top-level module evaluation
have settled. Each new request or DOM change restarts the quiet interval.
A timer scheduled for later than that interval can still change the page.
Use a selector for a specific result. When both conditions are present,
the selector must match through the quiet interval.

`idle_ms` accepts 1–5000, strictly less than the readiness deadline.
`timeout_ms` defaults to 5000 and accepts 1–30000. This deadline starts
after the initial load. If readiness times out, the loaded tab stays open.
In Rust use `Browser::wait_for`. The original `wait` method still works.

MCP actions resolve controls immediately by default. For a named `target`,
set `wait_ms` to 1–30000 to wait for a unique enabled control before
dispatch. Editing actions also wait for a writable control. Hidden or
missing controls can appear during the wait. Multiple matches, invalid
roles and expired revisions fail immediately. The action binds to the
revision that satisfied the wait and runs at most once. The deadline only
covers readiness before dispatch. Omit `wait_ms` with `element_ref` or
implicit focus. A supplied `revision` remains a strict precondition even
while waiting.

For an immediate named button click without a revision or popup capture,
the scripted page resolves the target once at dispatch. An unrelated timer
can update the DOM before this lookup. A route change, ambiguous name or
disabled target stops the operation. Reference-based clicks, explicit
revisions and waits retain their existing checks. The engine never retries
a dispatched click.

By default, `dashdom_wait` accepts a substring in any matching element.
Set `exact` to true to require a single element whose full text matches
after whitespace normalization. Provide a selector and nonblank,
case-sensitive `text` of at most 4000 characters. Add `idle_ms` when the
answer can change while the page updates. Both checks share the same
`timeout_ms` deadline. This example assumes an open pickup form.

```json
[
  {"name":"dashdom_fill","arguments":{"target":{"role":"textbox","name":"Store"},"value":"Pune","wait_ms":4000,"view":"summary"}},
  {"name":"dashdom_click","arguments":{"target":{"role":"button","name":"Reserve pickup"},"wait_ms":4000,"view":"summary"}},
  {"name":"dashdom_wait","arguments":{"selector":"#receipt","text":"Pune · 16:00 · reservation 1","exact":true,"idle_ms":40,"timeout_ms":4000,"view":"text"}}
]
```

To inspect the controls on a freshly loaded page, wait for a quiet
interval and then request the Markdown view.

```json
[
  {"name":"dashdom_navigate","arguments":{"url":"https://dattadhebe.github.io/dashdom/routes.html","idle_ms":100,"view":"overview"}},
  {"name":"dashdom_wait","arguments":{"selector":"button","idle_ms":100,"timeout_ms":3000,"view":"markdown"}}
]
```

Browser failures in MCP include a `diagnostic` object alongside the existing
error message. The CLI flag `--json-errors` prints a diagnostic to stderr
on runtime failure. Argument parsing still uses the normal CLI help.
`code`, `stage` and `hint` are fixed categories and instructions, with
no submitted values or page code. For example, a timeout calls for checking
the wait condition. An expired reference calls for reading the current page.
Never automatically resubmit a form on timeout.

### Static crawling (source build)

`dashdom crawl URL` uses the same network policy as navigation. It follows
links on a single origin, ignores fragments, skips `rel=nofollow` and
template links, deduplicates destinations and sends no cookies. It runs
no JavaScript by default. Use [scripted crawling and checkpoints](CRAWLING.md)
for dynamic links, structured results and resumable queues. A redirect is
a separate request subject to the same checks.
The Rust entry points are `dashdom::crawl::crawl` for basic crawls,
`crawl_with` for custom settings and `crawl_with_button` for a reviewed
single-document observation.

| CLI option | Default | Limits |
| --- | ---: | --- |
| `--max-pages` | 10 | 1–100 page requests including redirects and failures |
| `--retries` | 0 | 0–3 additional attempts per document for [transient failures](CRAWLING.md). Each attempt consumes a page request. Available since v0.9.0 |
| `--max-depth` | 2 | 0–10 link hops, with the seed at depth 0 |
| `--path-prefix PATH` | unset | Restrict [requests to one path](CRAWLING.md#limit-requests-to-one-path) and its descendants on the seed origin. The first `/robots.txt` lookup is exempt |
| `--deduplicate` | on | Explicitly request URL deduplication after fragment removal |
| `--respect-robots` | on | Explicitly request the built-in rules. There is no bypass |
| `--require-robots` | off | Stop for a missing robots file, including 404 and 410 |
| `--adaptive` | off | Slow all subsequent requests after HTTP 429 or 503 |
| `--structured` | off | Read articles, tables, JSON and JSON-LD from the current document |
| `--schema` | unset | Validate the extracted object using one trusted local schema file. Requires `--structured` |
| `--fingerprints` | off | Compare successfully extracted pages and save a manifest. Requires `--output` |
| `--incremental PREVIOUS` | unset | Compare against a previous `fingerprints.json`. Implies `--fingerprints` |
| `--changed-only` | off | Omit unchanged pages from the export. Requires `--incremental` |
| `--checkpoint NEW_DIR` | unset | Save a query-free queue after each committed attempt. Use `--output` to include the page exports |
| `--resume FILE` | unset | Continue a [trusted checkpoint](CRAWLING.md#save-work-and-continue) with matching settings |
| `--sitemaps` | off | [Discover sitemap pages](CRAWLING.md#sitemap-discovery) at depth one with up to eight additional GETs including redirects |
| `--pagination` | off | Prioritize [explicit next links](CRAWLING.md#pagination-and-canonical-links) from same-origin `link` and `a` elements |
| `--canonical` | off | Append at most one [canonical destination](CRAWLING.md#pagination-and-canonical-links) per page without merging different URLs |
| `--output` | unset | Save an [ordered export and resumable checkpoints](CRAWLING.md#export-a-resumable-crawl) to a new directory. Incompatible with `--checkpoint` |
| `--format` | jsonl | Select `jsonl`, `csv` or `markdown` for the exported files. Requires `--output`. The CLI still reports JSON on stdout |
| `--concurrency` | 2 | 1–8 concurrent requests |
| `--delay-ms` | 500 | 0–60000 milliseconds between request starts across all workers |
| `--language` | en | Request and script language tag |
| `--javascript` | off | Run scripts in a fresh tab for each HTML document. Script requests must be anonymous same-origin GETs |
| `--max-scripts` | 64 | 1–256 [script slots per document](CRAWLING.md#script-count-per-page). Requires `--javascript` and conflicts with `--observe-button` |
| `--max-subrequests` | 32 | 0–128 script requests across the crawl including redirect hops. Requires `--javascript` |
| `--idle-ms` | 150 | 1–5,000 ms of DOM and network quiet per page. Requires `--javascript` |
| `--wait-for` | unset | Require a CSS match in addition to the idle interval. Requires `--javascript` |
| `--overview` | off | Add a structured overview for each HTML page |
| `--extract` | unset | CSS selector for the ordered per-page `texts` array |
| `--limit` | 100 | 1–100 texts per page when extracting |
| `--compare-static` | off | Requires `--extract` and `--javascript`. Adds a [same-response control](CRAWLING.md#javascript-and-extraction) |
| `--observe-button NAME` | absent | Run one [reviewed button observation](CRAWLING.md#one-reviewed-button-source-build) with networking closed before the click. Requires `--compare-static` and an explicit `--max-subrequests` |
| `--expect-before TEXT`, `--expect-absent` | absent | Require exactly one of these initial states with `--observe-button` |
| `--recover-scripts` | off | Requires `--javascript`. Report [partial reads](CRAWLING.md#partial-reads) after recoverable script and startup listener failures |

The crawler first checks `/robots.txt`, following at most five same-origin
redirects. It honors DashDOM or wildcard user-agent groups, allow and
disallow patterns and the strictest applicable crawl delay or request rate.
A missing file (404 or 410) allows traversal unless
`--require-robots` is set. Unavailable rules and unsupported delays above 60 seconds
stop the crawl. The rules lookup is separate from the page budget.
Each HTML page contributes at most 256 candidate links. URLs are limited
to 4096 bytes. The JSON report lists request outcomes, redacted URLs,
titles and text previews. Check `blocked`, `truncated` and per-page `error`
before treating a crawl as complete. Page text can contain private data.

When the `javascript` report is present, `javascript.max_scripts` gives
the nondefault per-page limit. An omitted field means 64. A seed denied
by robots can lack the entire `javascript` object. With `--compare-static`,
`pages[].control.script_candidates` counts eligible HTML script elements
before asset loading, up to the configured limit plus one. That last
value signals overflow and gives a lower bound. The page reports
`error: "javascript"` with `control.initialized: false`. A smaller count
cannot rule out a later failure while loading dependencies.

### Locator records

The `dashdom_extract` tool has a locator mode used by the
[Playwright bridge](../integrations/cdp/PLAYWRIGHT.md). For example, an
MCP `tools/call` request can use these parameters.

```json
{"name":"dashdom_extract","arguments":{"selector":"main button","locator":true,"limit":25}}
```

This returns `revision`, `elements`, `truncated` and `next_offset` alongside
the redacted page URL. Each record includes a reference, ancestor references,
tag, selected attributes, text, an inferred name and DOM state. Some records
also include role, value or select options. The bridge uses those fields to
resolve a fresh match when the DOM changes. Visibility refers to markup
and supported inline styles. The engine has no coordinates or hit testing.

- The locator default is 100 records. A page has a 384 KiB record budget.
  Text is limited to 4,000 characters per element and carries `text_truncated`.
- Continue with the same selector, `offset` set to `next_offset` and the
  original `revision`. A null offset ends the result. On a stale revision,
  start a new read. `locator` and `text_only` are mutually exclusive.
- Script bodies and recognized private input values are omitted. Content
  and attributes supplied by a page can still include personal information.
  A record for a non-control does not imply support for clicking it.

The optional Python bridge accepts a stock Playwright 1.66.1 client via
`chromium.connect_over_cdp`. It resolves native locators and supports
selected actions, assertions and accessibility snapshots. Its bounded
[XPath and regular expression support](../integrations/cdp/SELECTORS.md)
applies to Playwright calls. MCP `selector` arguments still use CSS.
The [source bridge](../integrations/cdp/SELECTORS.md#playwright-css)
also handles bounded Playwright CSS extensions, including text, grouping
and sibling selectors. The bridge cannot inspect pixel geometry, test
occlusion or run arbitrary client code. The v1.1.0 bridge cannot enter
frames. See [frame discovery](#frame-discovery-and-popup-capture) for
the separate child sessions in v1.2.1.

### Relative URLs (source build)

The JavaScript URL constructor passes [987 pinned Web Platform Tests](results/compat-windows/urls-current.json),
including file paths, opaque URLs and paths beginning with two slashes.
Constructing a URL grants no file access. Network navigation remains HTTP(S).

Snapshots, CSS extraction, article links and clicks use the first active
`<base href>` in the document. For example, on `/docs/page` with
`<base href="guides/">`, a link to `start` leads to `/docs/guides/start`.
The page's own URL stays unchanged. DashDOM falls back to the page URL
if the base is missing, invalid, outside HTTP(S) or longer than 16 KiB
before or after resolution. A later base cannot override the first.

JavaScript can read the resolved URL through `link.href`, the original
attribute through `link.getAttribute("href")` and the base through
`document.baseURI`. A history update keeps an existing base in effect.
Changing or removing the base affects subsequent reads, clicks, `fetch`
calls, XHR opens, relative history updates and form actions. A missing or
empty form action still submits to the current page. An XHR keeps the
destination it resolved at `open()` even if the base changes before `send()`.

Script sources, inline imports and import maps use the base captured
when DashDOM prepares the page's scripts. Changing the base does not
rewrite those imports. The page URL still determines the origin for
storage, cookies, history checks, form submissions and network policy.

### Read articles and tables

Open the page with `dashdom_navigate` first. For JavaScript-driven pages,
wait until the relevant content is ready. Then request either view of the
loaded document. These reads make no network requests.

```json
[
  {"name":"dashdom_article","arguments":{"limit":5}},
  {"name":"dashdom_table","arguments":{"index":0,"limit":5}}
]
```

Both return a redacted source `url`, `revision`, zero-based `offset`,
`total` and `next_offset`. The unit is one block for articles or one data
row for tables. The default is 10 per call, with a range of 1–20.
To continue, pass the same session, table index if applicable, and
`revision`, using the previous `next_offset` as `offset`. Stop at null.
If the page changes, restart at zero. You can also pass the revision
from an article to a table read to ensure both describe one document.

**Articles.** The `root` is the first visible article with readable text,
the first such main element or the body. Each entry in `blocks` has a
`tag`, `text`, `links` with labels and HTTP(S) destinations, and a
`truncated` flag. Headings keep their level. The view omits navigation,
sidebars, footers, forms, tables and hidden content. Blocks hold up to
1,000 Unicode characters and four links with labels up to 256 characters.
Use `dashdom_text` for longer passages. This is a DOM-based reading aid.
It can miss content on sites with several articles or unusual markup.

**Tables.** The result includes `index`, `table_count`, `caption`,
`columns`, `rows` and `truncated`. Start at table 0. A value at
`rows[i][j]` belongs to `columns[j]`. Headers preserve duplicate and
empty labels. Header groups and leading column header rows form labels
such as “Weekday / Arrival”. Row headers remain data. Merged cells
repeat across their covered positions within the row group. Short rows
are padded with empty strings. Nested HTML tables have their own indices.
Hidden rows are omitted. Hidden cells reserve blank positions to keep
later values aligned. CSS layout is not applied. Invalid or
overlapping spans and tables wider than 32 columns return an error.
Captions, column labels and cells are limited to 256 characters each.
Check `truncated` for clipping and `next_offset` for additional rows.

Use `Browser::article` or `Browser::table` from Rust. The CLI accepts
`--article` or `--table INDEX` with optional `--limit` and `--offset`.
Each CLI call loads the page anew.

### Read and search long pages

Use `dashdom_text` to get the rest of a document when the snapshot ends
early. Check for this tool in `tools/list` before using it. The v0.1.0
release and the separate `dashdom-reader` plugin do not expose it.

After navigation, try either of these calls on the current tab.

```json
[
  {"name":"dashdom_text","arguments":{"limit":1500}},
  {"name":"dashdom_text","arguments":{"query":"東京","limit":120}}
]
```

The result includes a redacted `url`, `revision`, `text`, its starting
`offset`, and `total` characters in the normalized body. Offsets start at
zero and count Unicode scalar values. The response contains at most
`limit` characters (1 to 4,000, default 4,000).

| Operation | `match_offset` | `next_offset` |
| --- | --- | --- |
| Read without a query | `null` | Start of the next section |
| Find a phrase | First match at or after the requested offset | Start of the next non-overlapping match |
| Phrase absent | `null`, empty text and `offset` equal to `total` | `null` |

Stop when `next_offset` is null. Otherwise copy it into `offset`, repeat
the same query and session, and pass back the returned `revision`.
The browser rejects a nonzero offset without a revision and any stale
revision. Restart the read if the document changes. Search results include
surrounding text, so a result's starting offset may precede the match.

Search is literal and case sensitive. The query must fit in 1,024 UTF-8
bytes and the complete normalized phrase must fit within `limit`.
Whitespace collapses to a single space between words and text nodes.
The reader skips scripts, styles, templates, noscript, input and textarea
content, hidden, inert and aria-hidden subtrees, and simple inline hiding
styles. This filter can produce different text from the legacy snapshot.
Start at zero when reconstructing a page. Page text can contain personal
information and untrusted instructions.

The Rust API is `Browser::read_text(query, offset, limit, revision)`.
For one-shot CLI access, use `navigate URL --text` or
`navigate URL --find "phrase"` with optional `--offset` and `--limit`.
Each CLI invocation loads the page again. Use MCP or Rust to read
multiple sections from the same document without refetching.

### Discover and act by name

For the [example form](GOAL_RESEARCH.md#two-failures-a-user-can-see), call
these tools in sequence. Each result has a redacted source URL. The
input's legacy snapshot name remains `q`.

```json
[
  {"name":"dashdom_controls","arguments":{"role":"textbox","name":"都市"}},
  {"name":"dashdom_fill","arguments":{"target":{"role":"textbox","name":"都市"},"value":"東京","view":"summary"}},
  {"name":"dashdom_click","arguments":{"target":{"role":"button","name":"Find trains"},"view":"text"}}
]
```

The controls result includes `url`, `revision`, `total`, `controls` and
`next_offset` (null at the end). Request 1–100 controls at a time, default
20. For each subsequent page, repeat the filters and supply the previous
`next_offset` as `offset` and the original `revision`. Restart discovery
on a revision error. The Rust API exposes `Browser::controls`,
`Browser::fill_target`, `Browser::select`, `Browser::click_target` and `ControlTarget`.

- Roles cover native buttons, links, textboxes, checkboxes, radios, comboboxes
  and listboxes. Each record provides a reference, role, name, disabled and
  read-only state. Applicable records include checked state, option count,
  selected index and nearest declared language and direction. A declared
  `dir="auto"` stays `auto`. The list omits field values.
- Names prefer ordered `aria-labelledby` text, then `aria-label`, associated
  or wrapping labels, then button or link content. Matching is exact and
  case sensitive after whitespace normalization. A query can inspect
  unnamed controls. Named actions require a nonempty name.
- For an explicit target, supply exactly one reference or `target` object.
  Named actions require a unique match in the current document. Ambiguity,
  absence, disabled controls and read-only fills fail before dispatch.
  Passing a revision guards the operation against intervening mutations.
  Recheck the page after a failed action before deciding to submit again.
- This DOM view skips hidden, inert and aria-hidden subtrees and recognizes
  simple inline hiding styles. It does not implement the CSS cascade,
  hit testing, the entire accessible name algorithm or arbitrary ARIA widgets.
  A limit violation fails the scan. Limits include 1,024 UTF-8 bytes per
  normalized name, 32 referenced label IDs and a shared traversal budget.

### Keyboard and radio controls

Use the full MCP server or Rust API. Each press targets one current control
by reference or exact role and name. Pass the most recent `revision` to
reject a changed page. Moving focus changes the revision. Inspect
`dashdom_controls` for `focused: true` and the `checked` state on each
radio or checkbox. The Rust call is `Browser::press(target, key, revision)`
with `browser::Key`, including `Key::ShiftTab` for `Shift+Tab`.

| Key | Default behavior |
| --- | --- |
| `Tab`, `Shift+Tab` | Move forward or backward through supported native controls in the document. A radio group contributes one stop, preferring the checked member. |
| `ArrowRight`, `ArrowDown`, `ArrowLeft`, `ArrowUp` | Move and select within a named radio group. Hidden and disabled choices are skipped. Horizontal direction reverses under an explicit RTL direction. Left and right also move the caret or collapse the selection in a text field. |
| `Enter` | Activate a link or button, insert a line break in a textarea or attempt implicit form submission from a text input. |
| `Space` | Activate a button, radio or checkbox on key release. Insert a space at the caret or replace selected text in an editable text field. |
| `Escape` | Deliver key events for a page handler. |

For example, after opening a form, select a radio option and submit from
the text field. Confirm authorization before sending a real form.

```json
[
  {"name":"dashdom_click","arguments":{"target":{"role":"radio","name":"Window"}}},
  {"name":"dashdom_press","arguments":{"target":{"role":"textbox","name":"Passenger nickname"},"key":"Enter"}}
]
```

The first submit button owns the default action, even if disabled. With
no button, multiple text inputs prevent implicit submission. A page can
cancel a keydown, click or submit. Check the resulting page before
attempting another action. Radio grouping uses form ownership and a
nonempty, case-sensitive name. Form serialization respects explicit
`form` attributes and stops with an error above 4,096 controls.

### Focus and text editing

Use `dashdom_interact` to keep a caret or selection between calls. Its
Rust equivalent is `Browser::interact(target, action, text, revision)`
with `browser::Interaction`. Supply either an `element_ref` or an exact
`target` for `focus`. The other actions in the table accept these arguments
and use the currently focused control if both are absent. An omitted target
with no focused control fails. Pass the latest revision to guard against
a page change, including a change of focus.

| `action` | Behavior |
| --- | --- |
| `focus`, `blur` | Move focus to the target or remove focus from it. A focusable element with `tabindex` can be addressed by reference. |
| `select_text` | Select all text in an input or textarea that supports text editing. |
| `insert_text` | Insert `text` at the caret or replace the selection without generating individual key presses. Limit 65,536 UTF-8 bytes. |
| `type` | Send key events for each character in `text`. Limit 1,024 UTF-8 bytes. Carriage returns and line feeds are rejected. Use `dashdom_press` for Enter. |
| `backspace`, `delete` | Remove the selected text or one Unicode code point before or after the caret. |

Of the actions above, only `insert_text` and `type` take `text`. Both
require it. See [Shift and named events](#shift-and-named-events) for
the additional actions in v1.2.1. After navigating
to the [example booking form](booking.html), run these calls in the same
session to replace the passenger nickname and release focus.

```json
[
  {"name":"dashdom_interact","arguments":{"action":"focus","target":{"role":"textbox","name":"Passenger nickname"}}},
  {"name":"dashdom_interact","arguments":{"action":"select_text"}},
  {"name":"dashdom_interact","arguments":{"action":"type","text":"Kai","view":"summary"}},
  {"name":"dashdom_interact","arguments":{"action":"blur","view":"text"}}
]
```

Scripts can cancel `beforeinput` or redirect focus. A successful call
can therefore leave the value unchanged. A changed field emits `input`
on edit and `change` on loss of focus. Handlers may make requests or
submit a form. Check the resulting state before repeating an action.
Selection offsets use UTF-16 code units. The engine handles surrogate
pairs at a normal caret but lacks full grapheme navigation, IME
composition, native validation UI and general shortcut simulation.

### Multi-select controls

A native `<select multiple>` exposes the `listbox` role. A single select
with `size` greater than one also uses this role. Check `multiple` before
choosing more than one option. Listbox details include `option_count`,
`selected_count` and the first 100 zero-based `selected_indices` in
document order. Use `dashdom_extract` on the option elements to inspect
their labels and values.

Try the [train search](https://dattadhebe.github.io/dashdom/routes.html)
with JavaScript enabled. These are sequential MCP tool calls.

```json
[
  {"name":"dashdom_select","arguments":{"target":{"role":"listbox","name":"Route features"},"values":["step-free","bike"]}},
  {"name":"dashdom_click","arguments":{"target":{"role":"button","name":"Find trains"}}},
  {"name":"dashdom_extract","arguments":{"selector":"#result","text_only":true}},
  {"name":"dashdom_go_back","arguments":{}},
  {"name":"dashdom_go_forward","arguments":{}}
]
```

Expect G24 on platform 3. Back restores the initial message and Forward
restores the result. Use `values: []` to clear the selection. A single
select accepts at most one value. `dashdom_fill` still accepts one option value.

Pass up to 100 values totaling at most 65,536 UTF-8 bytes. An unavailable
value fails the operation before it changes the selection. A multi-select
matches all enabled options with a requested value. A changed set emits
one input event followed by one change event. Forms and `FormData` include
each selected enabled option under the same field name in document order.
The option collection is limited to 4,096 entries.

### Single-page navigation

Scripts can call `history.pushState` and `history.replaceState` with
JSON-compatible state up to 64 KiB and a same-origin HTTP(S) URL up to
16 KiB. State is serialized as JSON. DashDOM omits object properties
whose value is `undefined` and stores `undefined` array slots or a top-level
`undefined` as `null`. Read it with `history.state`.
The current URL drives `document.URL` and `location`. It also resolves
relative requests unless the page supplies a [base URL](#relative-urls-source-build).
A push after going back discards the forward branch. Replacing a route
keeps the current position.

Routers can wrap `History.prototype.pushState` and `replaceState`.
Reads of `history.state` share one object while its entry is active.
Editing that object leaves the saved JSON unchanged. Traversal restores
the saved value and shares it with `PopStateEvent.state`. A rejected
write leaves the active state and address unchanged.

Each same-document entry inherits the current `history.scrollRestoration`
preference (`auto` or `manual`). Traversal restores the preference. DashDOM
has no visual position to restore. `HashChangeEvent.oldURL` and `newURL`
preserve the whole fragment, including any additional `#` characters.

Within the live document, Back and Forward preserve the DOM, element
references and JavaScript environment. Scripts can use `history.back()`,
`history.forward()` and `history.go(delta)` for these entries. Traversal
dispatches `popstate` and, when the fragment changes, `hashchange`.
Fragment links and `location.hash` can also change the route. Events run
synchronously. A push or replacement emits neither event.
Scripts cannot traverse into another document or reload with `go(0)`.
Use the MCP history tools to cross documents. They issue a GET, so obtain
fresh references after the load.

### Writing HTML from a classic script

In v2.1.1, `document.currentScript` identifies the executing
classic script, including a dynamically loaded external script. It returns
`null` in modules and after evaluation, including during promise callbacks.

An inline classic script in the original page, or an external classic
script there without `async` or `defer`, can call `document.write(...parts)`.
DashDOM joins the arguments and parses one complete HTML fragment per call.
`document.writeln(...parts)` adds a newline. A script can read the new nodes
immediately. Repeated calls insert in order after the script. Body content
written from the head goes before the original body children.

```html
<main>
  <script>
    for (const train of ["G24", "K83"]) {
      document.write("<p>", train, "</p>");
    }
  </script>
  <footer>End of departures</footer>
</main>
```

The page's DOM mutation budget applies. DashDOM parses the initial page
before execution, so tags cannot span calls. Scripts inside the written
HTML stay inert. Writes from modules, dynamically loaded scripts, external
`async` or `defer` scripts and later callbacks are ignored. There is no
implicit document replacement. See the [script tests](../tests/mcp_stdio/dynamic_scripts.rs).

### Dynamically inserted classic scripts

A page can create a `script` element with `document.createElement`, set its
`src` and insert it into the document. Setting `src` after insertion also
works. A detached subtree or document fragment waits for connection. Up to
64 detached script elements can wait with a source at once. DashDOM resolves
the URL against the current base and schedules at most one fetch per element.
Moving that element or changing its source after scheduling cannot run it
again. Separate elements can fetch the same URL.

Requests use GET and enforce the document's script policy, same-origin
checks on every redirect, network restrictions and the shared page script,
byte and task limits. A successful fetch runs in the page's QuickJS realm
before the element receives `load`. A fetch failure fires the element's
`error` event. An ordinary JavaScript exception during late execution
reports a generic window `error` followed by the element's `load`. Startup
script failures are strict by default. VM errors and execution deadlines
can still stop a [recovery crawl](CRAWLING.md#partial-reads).

This path supports external classic scripts with an empty type,
`text/javascript` or `application/javascript`. Scripts parsed from
`innerHTML`, dynamic inline code and `nomodule` elements stay inert.
Nonempty integrity metadata fails closed because verification is unavailable.
Execution order follows response completion. Explicit `async=false`
ordering and dynamically inserted module script elements are unsupported.
Use native `import()` for lazy modules.

### JavaScript modules

Inline and external `<script type="module">` entries run after classic
scripts. A module or classic script can call `import()` to load a dependency
on demand, including from a click or timer. The promise resolves to the
module namespace. Handle errors with `catch`. Use `dashdom_wait` for
application output because imports can finish after the initial snapshot.

```html
<script type="importmap">
{"imports":{"stations":"./stops.js","ui/":"./components/"}}
</script>
<script type="module">
  const {stationList} = await import("stations");
  document.querySelector("output").textContent = stationList("G24");
</script>
```

QuickJS shares the page's module cache across static imports, dynamic
imports and external module entries. Relative paths resolve against the
importing script's final response URL, including after redirects. Inline
scripts use the document's base URL. External modules must return a successful
response and a JavaScript media type. `import.meta.url` exposes the final URL
for external modules and the captured base for inline modules.

Within a module, [`import.meta.resolve(specifier)`](https://html.spec.whatwg.org/multipage/webappapis.html#hostgetimportmetaproperties)
returns a URL string synchronously. It uses the module's original base
and the document's import map, even when called later as a detached
function. Redirected modules resolve names from their final URL.

```js
const resolve = import.meta.resolve
const iconURL = resolve("./icons/arrow.svg")
```

No resource is fetched and no script slot is consumed by resolution.
Actual imports still check network permissions. Unmapped bare names,
blocked targets and specifiers or resolved URLs above 16 KiB throw
`TypeError`. See the [local comparison](../benchmarks/compat/IMPORT_META.md)
for the expected request sequence.

Place inline maps before the first module script. `imports` supports exact
keys and slash-terminated prefixes. `scopes` selects mappings by importer
URL, trying more specific matches first. Earlier maps keep their entries.
Targets must be URL-like. A null or invalid target blocks the matching
specifier. Unmapped bare names fail. Map limits per document are 256 KiB
of JSON and 1,024 entries including scope keys. Malformed map JSON or
nonempty integrity metadata fails page initialization. External and late
maps are ignored. Import attributes and non-JavaScript module formats
are unsupported.

Module sources, inline maps and classic scripts share the page's script
count and 8 MiB source limit. Linking a new dependency uses a slot even
when it has no tag in the HTML. Reusing a linked dependency costs no
additional slot. Static dependencies link on the page thread. Deep graphs
can exceed the QuickJS stack limit. A blocked initial dependency can fail
navigation. Disabling JavaScript skips the graph entirely.

Only `crawl --javascript --recover-scripts` can continue past certain
module evaluation errors. After successful linking, DashDOM checks each
entry module's evaluation promise once it settles, including after a
top-level `await`. It can recover a native error with the direct prototype
of `Error`, `TypeError`, `ReferenceError`, `URIError` or `EvalError`.
Each recovered rejection adds one to `pages[].script_issues.exceptions`.
The development build applies the same eligibility checks to errors
escaping `setTimeout`, `setInterval`, `requestAnimationFrame` and
`requestIdleCallback` callbacks. It keeps queued work without retrying
the failed invocation. A repeating timer can still fire again. Classic scripts,
startup listeners, module evaluations and these callbacks share the
64-exception allowance. Treat any [script issue](CRAWLING.md#partial-reads)
as evidence of a partial read.

Proxies, prototype lookalikes, thrown strings, `RangeError` and
`SyntaxError` do not qualify for module evaluation recovery. Neither do
host refusals, including `import.meta.resolve()` failures, or loader
rejections propagated directly from `import()`. Argument conversion
can throw before the loader sees a request. A page can catch its own
import failure. DashDOM tracks up to 64 pending or failed dynamic imports
by identity to distinguish loader failures from independent errors.
If that tracker fills and another entry is needed, further module and callback errors
stop the read. Invalid maps, wrong module MIME types, compile or link
errors and exhausted execution limits remain fatal. A missing or
denied static source follows the separate rule for skipping a dependent
module before evaluation.

### Cross-origin modules

By default all module requests stay on the page origin. Use the following
options only when the task permits sending requests to other hosts and
running their code. This setting applies to every tab in that process.

```sh
dashdom --allow-cross-origin-modules mcp
dashdom --allow-cross-origin-modules navigate https://example.com/
```

Rust callers can use `NetworkPolicy::new(false).with_cross_origin_modules(true)`.
A foreign module GET sends `Origin`, omits cookies and ignores `Set-Cookie`.
Each foreign response, including a redirect, must have one
`Access-Control-Allow-Origin` header with the document origin or `*`.
Once a request reaches a foreign origin it cannot redirect to a different
one. HTTPS pages cannot load HTTP modules. The DNS, destination, timeout,
media type and size checks still apply. A rejected response cannot undo
the initial GET. Approved modules run in the document's JavaScript realm
and can access its DOM and script-visible data. This flag leaves classic
scripts, forms, page `fetch` and XHR restricted to the document origin.

### Single-page application checks

The [Preact test](../scripts/check_preact.py) serves a small app and the
unmodified Preact 10.26.4 module over loopback. It verifies the archive
hash before extracting the module in memory. With Python 3.11 or newer and
a release build, run both modes from the checkout.

```sh
curl -fLo target/preact.tgz https://registry.npmjs.org/preact/-/preact-10.26.4.tgz
python -B scripts/check_preact.py target/release/dashdom target/preact.tgz
python -B scripts/check_preact.py target/release/dashdom target/preact.tgz --dynamic
```

The test checks initial rendering, two selections, two Back steps and one
Forward step with one HTML request and one module request. It covers a small
HTML component tree. `childNodes` and `attributes` are snapshots.

DashDOM supports unprefixed SVG and MathML element creation
through `createElementNS` alongside HTML. An agent can read chart labels,
clone a subtree and distinguish `viewBox` from `viewbox`. Prefix resolution,
geometry and painting remain outside this subset. Element, text and comment
nodes expose `previousElementSibling` and `nextElementSibling`, skipping text
and comments. Synthetic keyboard events retain the supplied Ctrl, Shift,
Alt, Meta, repeat, composition and location values. `getModifierState`
recognizes Control, Shift, Alt and Meta.

### Desktop media and style queries

The development build exposes a fixed 1280 × 720 CSS pixel desktop
through `innerWidth`, `innerHeight` and `screen`, with a device pixel
ratio of 1. The profile uses a light color scheme, a fine pointer with
hover and no reduced-motion preference. It stays the same across hosts.

```js
const desktop = matchMedia("screen and (min-width: 60em)");
const dark = matchMedia("(prefers-color-scheme: dark)");
const root = document.scrollingElement;
```

`matchMedia()` returns a distinct `MediaQueryList` each time. It supports
common media types, comma-separated alternatives, grouped conditions,
size and resolution comparisons, aspect ratios, color, input capabilities
and preference queries. Unknown features stay unknown under negation.
Inputs over 4,096 UTF-16 code units or 16 levels of nesting return a
nonmatching query. The parser covers a subset of CSS syntax and units.
The list accepts change listeners, including `addListener` and
`removeListener`, and synthetic `MediaQueryListEvent` events. There are
no automatic display changes or resize notifications.

`document.compatMode` follows the HTML parser. In standards mode
`document.scrollingElement` returns the document element. In quirks mode
it returns the body. Scroll offsets stay at zero.

`getComputedStyle(element)` provides a live, read-only view of inline
declarations, common element defaults and selected inherited values
including color, visibility and custom properties. It follows reparenting.
Pseudo-element and detached-element reads return empty values.

### Root custom properties

On the development branch, a script can read a literal such as
`--govuk-breakpoint-tablet: 40.0625rem` from an embedded `<style>`
using `getComputedStyle(document.documentElement).getPropertyValue(name)`.
Descendants inherit the value, including through assigned slots and
shadow hosts. A retained view reflects text edits, `style.media` changes
and node removal. Reading the computed value leaves `element.style`
unchanged. [See the four local workflows](results/service-navigation/).

- The parser accepts top-level `html` and `:root` selectors, alone or
  in a list of these selectors. Property names are case sensitive.
  Priority, specificity and source order decide between declarations.
  An important rule beats a normal inline value. Inline values win
  ties at the same priority. Inline `setProperty` accepts the optional
  `"important"` argument and `getPropertyPriority` reports it.
- Only document HTML style elements with an empty or CSS type and
  empty, `all` or `screen` media participate. Each Content Security
  Policy must permit the block through `style-src-elem`, `style-src`
  or `default-src`, in that order. An allowed nonce can authorize a
  block. Hash-only permissions are unsupported.
- The document allows at most 128 eligible blocks, 256 KiB of combined
  CSS text and 256 distinct supported properties. Exceeding a total
  discards all embedded values. The parser skips individual names over
  256 bytes and values over 4,096 bytes.
- The subset accepts identifiers, numbers, dimensions, percentages,
  hashes, strings and commas. It skips other selectors, at-rules,
  functions including `var()` and unsupported values. An earlier
  supported value can therefore remain visible. There is no external
  CSS loading, full cascade, stylesheet object model or layout.

### Link URL components

In the development build, HTML anchors and image map areas expose
`HTMLAnchorElement` and `HTMLAreaElement`. Their URL fields resolve
against the current document base. Reading `link.pathname`, `link.hash`
or `String(link)` leaves a relative `href` intact. Setting a component
such as `link.search` writes the serialized URL to the attribute. An
observer can see the mutation. This edit neither navigates the page
nor grants access to the destination. The origin is read-only.

### Parsing HTML into a separate document

In the development build, `new DOMParser().parseFromString(markup, "text/html")`
parses HTML without running its scripts or loading its resources. The new
document starts with the current page URL. Its own first `<base href>`
can change how it resolves links. The active page's base stays unchanged.
`document.implementation.createHTMLDocument(title)` instead starts at
`about:blank` and treats the optional title as plain text.

```js
const parsed = new DOMParser().parseFromString(
  '<base href="https://example.org/guide/"><a href="start">Start</a>',
  "text/html"
)
const link = parsed.querySelector("a")
const destination = link.href
document.querySelector("output").textContent = destination
```

The parsed document has no window or location. Its cookies are empty.
An element can be connected to that document and still be unavailable
to agent actions. `document.importNode(node, true)` copies a subtree.
`document.adoptNode(node)` detaches it and changes its owner in place.
Inserting it into another document also changes ownership. Inspect text
or selected fields directly when handling untrusted HTML. Parsing does
not sanitize markup for insertion into the active page.

Both documents draw from the same page mutation budget. XML, XHTML and
SVG parser modes throw `NotSupportedError`. Unknown MIME types throw
`TypeError`. Full document editing and independent browsing contexts
are outside this API.

### Element IDs on the window

In development builds a script can read a unique HTML element ID in the
main document as `window.counter` or, when the ID is a valid identifier,
as `counter`. For example, a page with `<output id="counter"></output>`
can assign `counter.textContent = 0` in a microtask. Ordinary browser
globals and script declarations take precedence. Assigning a value on
the window shadows the element. Deleting that value exposes it again
if the ID is still unique.

The lookup follows DOM edits and ignores detached nodes, templates'
contents, shadow trees and foreign elements. Duplicate IDs do not
produce collections. Access by `name` and named frame lookup are outside
this implementation. If the document exceeds 4,096 distinct HTML IDs or
256 KiB of distinct ID text, this lookup is disabled until the document
fits again. Use `document.getElementById` for explicit selection and
for v2.1.1. See the [offline counter case](results/launch/pilot-control/#counter-source-separate-first-attempts).

### DOM ranges and selections

A page can select text after an edit or offer a manual copy action when
the clipboard is unavailable. The following example selects all text
inside a command, including its nested elements.

```js
const range = document.createRange()
range.selectNodeContents(document.querySelector("#command"))
const selection = document.getSelection()
selection.removeAllRanges()
selection.addRange(range)
const command = selection.toString()
```

- A [live range](https://dom.spec.whatwg.org/#interface-range) stores two
  ordered boundaries. Text and comment offsets count UTF-16 code units.
  Other offsets count child nodes, including text and comments. A range
  starts collapsed at offset zero in its document. Moving a boundary
  past the other or into a different tree collapses both at the new point.
- Use `selectNode`, `selectNodeContents`, the start and end setters,
  `collapse`, `cloneRange`, `compareBoundaryPoints`, `comparePoint`,
  `isPointInRange` and `intersectsNode` to choose and compare intervals.
  A `StaticRange` keeps the original containers and offsets after edits.
- `cloneContents()` copies the selected branch into a document fragment.
  `extractContents()` moves fully selected nodes and copies partial
  ancestors. `deleteContents()`, `insertNode()` and `surroundContents()`
  edit the tree through the usual mutation limits. A wrapper cannot
  split a partially selected element.
- `createContextualFragment(markup)` uses the starting element or a
  character node's parent as its parsing context. For example, a range
  in a `tbody` accepts `<tr><td>7</td></tr>`. With no suitable element
  the context is a body. The parser uses the element name and namespace,
  without inheriting context attributes or a surrounding form pointer.
  Scripts in the fragment stay inert.
- `CharacterData` supports `length`, `substringData`, `appendData`,
  `insertData`, `deleteData` and `replaceData`. A connected text split
  moves later endpoints into the tail. An endpoint exactly at the split
  stays in the original node. Replacing a node's whole data resets its
  character offsets to zero. When a split falls inside a surrogate pair,
  the JavaScript nodes preserve both code units. Native serialization
  represents isolated surrogates with the Unicode replacement character.
- `window.getSelection()` and `document.getSelection()` share one
  [selection](https://www.w3.org/TR/selection-api/) for the active document.
  Each attached inline frame has its own selection. Documents without
  a browsing context return `null`. Moving or removing a selected
  subtree returns its endpoints to the former parent.
- A selection retains the supplied range by reference. Anchor and focus
  can run backwards. A queued `selectionchange` event on the document
  coalesces changes made before its delivery. Input and textarea offsets
  remain separate.

Selection text follows DOM text nodes in tree order without CSS line
breaks, style filtering or layout. This API exposes no clipboard access,
pixel geometry, visual caret movement or native editing commands.

### Media fallback text

A page can offer a transcript when a clip cannot play. DashDOM does
not load, decode or play audio or video. It exposes `HTMLMediaElement`,
`HTMLAudioElement`, `HTMLVideoElement` and `new Audio(url)` to scripts.
The [HTML playback algorithm](https://html.spec.whatwg.org/multipage/media.html#dom-media-play)
allows a browser to deny playback. DashDOM always does so, including
after a click and when muted.

```js
const video = document.querySelector("video")
video.play().catch(error => {
  if (error.name === "NotAllowedError" || error.name === "NotSupportedError") {
    document.querySelector("output").textContent = "Read the transcript"
  }
})
```

- `play()` returns a promise rejected with a `NotAllowedError` DOMException.
  `canPlayType(type)` returns an empty string for every type.
- `src` resolves against the document base. `currentSrc` stays empty,
  `paused` stays true and `duration` stays `NaN`. `readyState` remains
  `HAVE_NOTHING` and `networkState` remains `NETWORK_EMPTY`.
- `pause()` and `load()` leave the element idle. A finite `currentTime`
  assignment stores a pending starting position. Time never advances.
  Setting `muted` changes the local state and queues `volumechange`
  when that state changes. No successful playback events fire.
- Scripts can still request a transcript through the ordinary Fetch
  API. The usual origin checks and resource limits apply. There is no
  media decoder, player UI or media timeline.

### Inline iframe documents

Page scripts can use a connected HTML `iframe` with a missing or empty
`src`, the literal `about:blank`, or an allowed `srcdoc`. DashDOM exposes
`contentDocument` and a small `contentWindow` view. Use the child
document to prepare a fragment and then copy it into the parent.

```js
const frame = document.createElement("iframe")
frame.hidden = true
document.body.append(frame)
const child = frame.contentWindow.document
child.open()
child.write("<!doctype html><p>North ")
child.writeln("08:25</p>")
child.close()
document.querySelector("output").append(document.importNode(child.querySelector("p"), true))
frame.remove()
```

The [initial blank document](https://html.spec.whatwg.org/multipage/iframe-embed-object.html#the-iframe-element)
makes no request. It inherits the creator's base URL at insertion.
`srcdoc` takes precedence over `src` and requires permission for the
inherited origin under the parent frame policy. A child `base` element
only affects that child. Views have a document, location with a read-only
`href`, event listeners, `parent`, `top`, `self`, `window`, `frameElement`
and `closed`. Removing the frame disconnects its view. Reattaching
creates a new document.

[Opening a child stream](https://html.spec.whatwg.org/multipage/dynamic-markup-insertion.html#opening-the-input-stream)
clears the child tree and listeners, keeps the document handle, sets
`readyState` to `loading` and uses the parent URL without its fragment.
A write to a closed stream opens it implicitly. Each write charges
the cumulative markup and parsed nodes against the page's shared
mutation budget. A split tag or character reference can span writes.
Closing the stream completes parsing, fires `DOMContentLoaded` at
`interactive` and dispatches load events at `complete`. A new stream
or removal during those events stops delivery for the old stream.
The parent waits for pending inline loads before its load event.

**Limits.** Scripts and resource URLs in the child stay inert. The view
has no separate JavaScript realm, navigation, cookie jar or nested frames.
A sandbox, `credentialless`, `csp` attribute, denied inline source or a
nonblank URL without `srcdoc` returns null for both getters. Child
controls and text stay outside parent MCP reads until a page script
moves or copies them. Complex parser reordering can replace child
nodes. Stream opening on the top document after parsing is unsupported.

### Editing a live element

Use `append()`, `prepend()` and `replaceChildren()` on elements to insert
strings as text or move existing nodes. Calling `replaceChildren()` with
no arguments empties the element. Moving a focused subtree clears the
previous focus. Use `lastChild` and `previousSibling` to inspect the new
order. Full browser focus event ordering remains incomplete.

In a build from this checkout, use `document.createDocumentFragment()`
to assemble a detached subtree. A template's `content` stays out of
document queries and actions until inserted. Use `cloneNode(true)` or
`document.importNode(template.content, true)` to copy it. Appending
the fragment moves its children in order and empties it. The
[train list](../tests/fixtures/template-list.html) binds listeners to
each copy before insertion. The engine supports one active document per
page, snapshot collections and up to 4,096 nodes per insertion. It does not
import nodes across frames or copy JavaScript listeners when cloning.

`node.compareDocumentPosition(other)` reports the current tree order and
containment using the six `Node.DOCUMENT_POSITION_*` flags. Reordering
siblings updates comparisons immediately. Distinct documents, detached
roots, template contents and shadow trees compare as disconnected, with
a stable implementation-specific order between their roots.

### Walking the DOM and building selectors

In the development build, `document.createTreeWalker(root, whatToShow, filter)`
creates a live [TreeWalker](https://dom.spec.whatwg.org/#interface-treewalker).
Its `currentNode` starts at `root`. Use `nextNode()`, `previousNode()` or
the parent, child and sibling methods to move. A [NodeFilter](https://dom.spec.whatwg.org/#interface-nodefilter)
mask such as `SHOW_TEXT` runs before the optional function or `acceptNode`
method. `FILTER_SKIP` still visits children. `FILTER_REJECT` prunes the subtree.

Use `element.hasAttributes()` to check for attributes and
[`getAttributeNames()`](https://dom.spec.whatwg.org/#dom-element-getattributenames)
to list them in order. For IDs containing punctuation or leading digits,
use `document.querySelector("#" + CSS.escape(id))` to
[escape the identifier](https://drafts.csswg.org/cssom/#dom-css-escape).

### HTML dialogs

The development build supports [`HTMLDialogElement`](https://html.spec.whatwg.org/multipage/interactive-elements.html#the-dialog-element).
Use `show()` for a nonmodal dialog or `showModal()` on the active page.
Switching modes while open throws `InvalidStateError`. Wait for
`dialog[open]` to detect opening. A closed dialog can still match a CSS
selector, but `dashdom_extract` omits its text and snapshots omit its controls.

Opening fires a cancelable `beforetoggle`. Focus prefers `autofocus`, then
an eligible control, then the dialog. While a modal is open, agent
actions stay inside the top modal. Escape requests closure unless
`closedBy` is `"none"`.
`requestClose(value)` fires a cancelable `cancel`. `close(value)` skips
that event and sets `returnValue`. A successful `<form method="dialog">`
submission closes with the submitter's value without navigating.

Closing restores prior focus when possible for a modal or when focus
remained inside a nonmodal dialog. Pending transitions share one `toggle`
event. The `close` event also runs asynchronously. DashDOM does not draw
a backdrop, dismiss on outside clicks or simulate full browser focus order.

### Autonomous custom elements

Register a class that extends `HTMLElement` with `customElements.define()`.
Use `get()`, `getName()` and `whenDefined()` to inspect the page's
registry. A handler attached to a pending `whenDefined()` promise runs
after `define()` returns and before promise jobs the upgrade callbacks
schedule. Definitions upgrade existing matching HTML elements in place,
including elements in shadow roots. Use `upgrade(fragment)` for detached
content. A template's contents stay inert until cloned or moved.

Constructors, `connectedCallback`, `disconnectedCallback` and
`attributeChangedCallback` for `observedAttributes` cover common tree
and attribute edits. A failed upgrade fires an error event and is never
retried on that node. Replacement can deliver disconnection before the
new constructor runs. See the [lifecycle tests](../tests/mcp_stdio/custom_elements.rs).

Each page supports 256 definitions and 256 distinct pending names.
Use ASCII custom names of at most 128 characters. Each definition can
observe up to 64 attribute names of at most 128 UTF-16 code units each.
Each tree scan returns at most 4,096 candidates. A limit error during
post-insertion processing can leave the DOM edit in place.

Customized built-ins, scoped registries, form association, adoption
across documents, the `:defined` selector and complete reaction queue
ordering remain unsupported.

### Shadow DOM in page scripts

Use `element.attachShadow({mode: "open"})` on an eligible HTML host.
For a closed root, retain the return value of `attachShadow` because
`host.shadowRoot` returns `null`. Each root supports scoped selectors,
`getElementById`, `innerHTML` and child edits. Ordinary parent traversal
stops at the root. `getRootNode({composed: true})` follows the host chain,
and removing a host disconnects its shadow descendants.

Named and default slots expose `assignedNodes()`, `assignedElements()`
and flattened fallback content. Light children keep their original parents.
Composed events such as clicks cross the boundary and target the host
for outside listeners. `composedPath()` hides closed segments from those
listeners. Each tree reports its own `activeElement`.

Document selectors, MCP references, snapshots and text extraction stay
in the light DOM. Page scripts can expose results there for automation.
In development builds, changing a slot's assigned children queues a
bubbling, non-composed `slotchange` event. A direct edit to fallback
elements or text nodes also queues an event while the slot is empty.
Repeated changes to a slot share one delivery after mutation observers.
An edit during a listener queues another delivery. Components can use
`addEventListener` or `onslotchange` on the slot or its shadow root.
The [comparison](results/slot-events/) covers edits by page scripts.
It does not measure notifications during the initial parse.

Manual assignment, delegated focus and cloning or serializing
shadow roots remain unsupported. See the [shadow tree tests](../tests/mcp_stdio/shadow.rs).

### Declarative Shadow DOM

The development build recognizes an eligible host's first valid
`<template shadowrootmode="open">` or `<template shadowrootmode="closed">`
in the initial page HTML. The template leaves the light DOM and its
children become the shadow tree. Nested declarations work. An invalid
mode, an ineligible parent or a duplicate leaves an ordinary template.
Setting `innerHTML` or parsing an auxiliary document keeps templates inert.

Page scripts can read an open root during a custom element upgrade.
Calling `attachShadow` with the same mode clears and returns the parsed
root once. A mode mismatch or second call throws `NotSupportedError`.
The page's normal script loader skips scripts inside shadow trees.
The parser supports named slots and the mode attribute. It does not
implement the optional focus, cloning or serialization flags.
See the [browser comparisons](results/declarative-shadow/), the
[HTML parsing rules](https://html.spec.whatwg.org/multipage/parsing.html#parsing-main-inhead)
and the [DOM attachment algorithm](https://dom.spec.whatwg.org/#concept-attach-a-shadow-root).

### Form validation and submission

Clicks, implicit submission and `form.requestSubmit(button)` check eligible
fields unless the form has `novalidate` or the button has `formnovalidate`.
Invalid controls receive cancelable, non-bubbling `invalid` events. Canceling
one suppresses the default reporting behavior while the field still blocks
submission. `checkValidity()` returns the result. `reportValidity()` can also
focus the first unhandled invalid field. There is no graphical validation UI.

Controls expose live `validity`, `willValidate`, `validationMessage` and
`setCustomValidity(message)`. Pass an empty message to clear a custom error.
Checks cover required values, grouped radios, checkboxes, select placeholders,
email lists, absolute URLs, numeric bounds and steps, and text length after
user edits. Patterns use JavaScript Unicode regular expressions with limits
of 1,024 pattern and 8,192 value UTF-16 code units. Date and time constraints,
localized error messages and full browser pattern syntax remain unsupported.

A successful check dispatches a cancelable `submit` event with the
`submitter`. The button can override the destination and HTTP method with
`formaction` and `formmethod`. Calling `form.submit()` directly skips
validation and the submit event. Both paths construct form data and run
`formdata` listeners before encoding. `new FormData(form, button)` includes
the named submitter and also fires `formdata`. Submissions use URL-encoded
GET or POST under the same origin and content policies as other form
requests. See the [form tests](../tests/mcp_stdio/forms.rs).

### Choose how much to return

| `view` | Result for navigation, fill, select, press, interact, click and wait |
| --- | --- |
| `full` or omitted | Existing bounded snapshot |
| `summary` | URL and revision |
| `text` | URL, revision, title and bounded body text |
| `refs` | URL, revision and the snapshot's first 100 controls with tag, reference and text. Text is empty for input, textarea and select |
| `overview` | A combined content preview, product data, first table and named controls |
| `markdown` | URL, revision and a Markdown preview in `markdown` |

`Browser::overview` uses one document revision. It reads up to eight article
blocks with source links, 16 controls and three rows of the first visible
table. Use the article, controls and table tools for additional results.
`forms` counts form elements outside templates. `products` reads up to five
Product entries from at most 64 KiB of inline JSON-LD, including arrays
and `@graph`. It reports the name and, when available, the first offer's
price and currency. These are claims from the page. Verify pricing before
acting. Check `products_truncated` when the input or result limit is reached.
The CLI prints JSON for `--overview` and plain Markdown for `--markdown`.

In v2.1.1, `--markdown`, MCP `view: "markdown"` and
`Browser::markdown` read the same revision as the overview and can add
up to 16 more plain text blocks. A separate allowance of eight results
keeps a long list from crowding out a form's response. DashDOM looks for
`output`, `role="status"`, `role="alert"` and polite or assertive
`aria-live` regions. Each additional block or result can contain up to 512
Unicode characters, followed by an ellipsis when clipped.

The extra text skips editable fields and content hidden by markup or
supported inline styles. DashDOM does not compute stylesheet layout.
For exact values use CSS extraction. For longer articles use the paged
article tool. The JSON overview and `Overview::markdown()` still describe
the original preview. See the [content tests](../tests/mcp_stdio/content.rs).

For CSS extraction, `text_only: true` returns `{url, texts}` in document
order. The same selector and limit apply. All views retain both MCP
result representations. Compact replies reduce transfer size. The browser
still builds its bounded snapshot for change tracking.

### Example workflow

On the generated [release picker](../tests/fixtures/releases.html), navigate
to the fixture URL and find the select and submit button in `elements`.
Pass the returned references in place of the example strings.

```json
[
  {"name":"dashdom_fill","arguments":{"element_ref":"<select ref>","value":"linux"}},
  {"name":"dashdom_click","arguments":{"element_ref":"<button ref>"}},
  {"name":"dashdom_wait","arguments":{"selector":"#results a","timeout_ms":3000}},
  {"name":"dashdom_extract","arguments":{"selector":"#results a[data-channel=stable][data-supported=true]"}}
]
```

These are sequential `tools/call` parameters. Choose the largest numeric build
from the returned text, click that element's reference and verify the
destination. Reusing the old submit button must fail. Close the session.
Run `cargo test --locked --test mcp_stdio releases_via_stdio` to execute
the complete example with different catalogs and both response orders.

## Engine and compatibility

- **Navigation.** Reqwest and Rustls perform bounded HTTP(S) requests. Redirects
  are followed explicitly. Navigation commits after parsing and initial script
  execution. History holds 50 entries and truncates the forward branch after new
  navigation. Traversing to another document refetches it. There is no disk cache.
- **Cookies.** HTTP and `document.cookie` share a bounded host-only
  [cookie_store](https://docs.rs/cookie_store/) jar per tab. Parent-domain
  cookies are refused. Port numbers do not isolate cookies. Scripts cannot
  read or replace HttpOnly records. Secure cookies require HTTPS.
- **Languages.** Pass a single language tag such as `ja-JP` or `ar-EG` via
  `--language` or MCP `language`. It controls Accept-Language and the JavaScript
  navigator language. A fresh navigation defaults to English. Link, form and
  history navigation use current tab settings. HTML decoding checks the BOM,
  HTTP charset and direct head meta declarations within the first 1,024 bytes,
  then defaults to UTF-8. [encoding_rs](https://docs.rs/encoding_rs/) supports
  legacy encodings. Scripts and text reads from fetch and XHR use UTF-8. Explicit non-HTML
  media types open as inert text. Missing content type defaults to HTML.
- **Document.** Scraper, html5ever and ego-tree provide HTML parsing, CSS
  matching and tree storage. Rust owns the live nodes. Scripts can query,
  create, reparent and remove elements, set attributes, text and HTML,
  and insert HTML adjacent to a node. Common class list, dataset and simple
  inline style property updates are supported. Image elements expose DOM
  data without fetching or decoding images. Text inspection excludes scripts,
  styles, templates, noscript and hidden ancestors. CSS layout and computed
  visibility are unavailable. A text snapshot is not an accessibility tree.
- **JavaScript.** [rquickjs](https://docs.rs/rquickjs/) embeds QuickJS with a
  dedicated thread and fresh runtime per scripted page. The process reuses
  only the bytecode compiled from its own bundled browser API installer.
  [Source builds](ARCHITECTURE.md#javascript-startup) load 21 browser API
  groups on first use. These include optional element wrappers, validation,
  keyboard events, observers, styles, media queries, form submission,
  cancellation and network clients.
  `fetch`, `getComputedStyle` and `matchMedia` remain regular functions.
  Calling `fetch`, creating an object URL or reading `Headers`, `Response`,
  `Blob`, `ReadableStream` or `ReadableStreamDefaultReader` loads the request
  module for that page. XHR, Worker and EventSource load together and
  share the page's private transport and Blob store as needed. Reading a constructor
  returns the same object within a page. The lazy names
  use accessor descriptors, so code inspecting the descriptor's `value`
  directly can see `undefined`. Page replacements and deletions persist
  when related APIs load. The `indexedDB` property remains read-only.
  Inline and same-origin external classic scripts execute in document order
  after parsing. The host drains promise jobs and `queueMicrotask` callbacks
  and services timers, frame callbacks, asynchronous GET/POST fetch and XHR, and
  client actions. Concurrent HTTP responses reenter the page independently.
  See [dynamically inserted scripts](#dynamically-inserted-classic-scripts)
  for route chunks. `--no-js` or
  `javascript: false` skips page scripts. Static controls can still use the
  internal event and default-action code.
- **Fetch responses.** Page `fetch` resolves to a buffered `Response` with
  read-only `url`, `status`, `ok` and `bodyUsed`. Call `clone()` before
  reading for an independent copy. A whole-body read claims a non-null
  body immediately, even if `json()` fails to parse it. Further reads
  reject with `TypeError` and `clone()` throws synchronously. A null body,
  including HTTP 204, stays reusable. An empty body is consumed normally.
  `new Response(body, init)` accepts text, `URLSearchParams` or null.
  `Response.json(value, init)` serializes a local JSON value.
- **Binary bodies in development builds.** `bytes()`, `arrayBuffer()` and
  `blob()` preserve the buffered bytes, including NULs and malformed UTF-8.
  `text()` and `json()` decode UTF-8 and discard a leading byte order mark.
  Ordinary scalar values convert to text. Local responses also accept a
  [Blob](#blobs-and-object-urls), `ArrayBuffer`,
  typed array or `DataView`. DashDOM copies only the supplied view's
  byte range. A Blob's type supplies the default `Content-Type`.
- **Response streams.** A null body exposes `body === null`. An empty body
  exposes a stream whose first read finishes immediately. Use
  `response.body.getReader()` to pull `Uint8Array` chunks. Each pull copies
  up to 4 KiB from a byte buffer or encodes up to 4,096 UTF-16 code units
  from a string, keeping surrogate pairs together (up to 12 KiB of UTF-8).
  An active reader locks the stream. Before any read, `releaseLock()` allows
  cloning or whole-body reads again. A read or cancellation sets `bodyUsed`.
  After a partial read, a new reader can continue from the same cursor.
  `reader.closed`, `reader.cancel()` and unlocked `stream.cancel()` are
  supported. Cancellation discards only the remaining buffered data for
  that response. Development builds also support `for await (const chunk of stream)`
  on response bodies and Blob streams. Exiting early cancels the stream.
  Iterate over `stream.values({preventCancel: true})` to release the lock on
  exit and leave unread bytes for another reader. User-defined sources, BYOB
  readers, piping and streaming network delivery remain unavailable.
- **Response metadata in development builds.** `Response.headers` is an
  iterable `Headers` list. Use `get`, `has`, `keys`, `values`, `entries` or
  `forEach`. Lookups ignore case. Network lists are immutable. Use
  `new Headers(response.headers)` for an editable copy with `append`,
  `set` and `delete`. Local `Response` constructors accept `headers` and
  `statusText`, infer content types for text, JSON and URL-encoded data,
  and ignore cookie-setting fields. A clone has an independent list.
  `type` is `basic` for a same-origin fetch and `default` for a constructed
  response. `redirected` reports whether the transport followed a redirect.
  HTTP/1 uses the conventional phrase for the status code. HTTP/2 supplies
  no reason phrase. Custom wire phrases are unavailable.
- **Network header limits.** HTTP fetch and XHR expose only the final response's
  `Cache-Control`, `Content-Language`, `Content-Length`, `Content-Type`,
  `Expires`, `Last-Modified` and `Pragma`. DashDOM uses the seven default
  [Fetch safelisted names](https://fetch.spec.whatwg.org/#cors-safelisted-response-header-name)
  even on same-origin requests. Every list allows 128 fields and 16 KiB
  of names and values combined, counting repetitions. Excess data fails
  the operation. Arbitrary request headers remain unsupported. For POST
  requests only the existing restricted content types can be selected.
- **Buffered XHR.** XHR exposes `responseURL`, `statusText`, `getResponseHeader()`
  and [`getAllResponseHeaders()`](https://xhr.spec.whatwg.org/#the-getallresponseheaders()-method)
  at completion. Reopening or aborting clears response metadata.
  In development builds, set `responseType` to `"blob"` or `"arraybuffer"`
  before `send()` to read binary data from `xhr.response`. Text remains the
  default and `"json"` parses the text as JSON. Accessing `responseText`
  with a non-text response type throws `InvalidStateError`.
- **Document lifecycle.** `document.readyState` starts at `loading` and
  changes to `interactive` before `DOMContentLoaded`. Each state change
  dispatches `readystatechange`. After microtasks and pending dynamic
  classic scripts settle, the state becomes `complete`. The window receives
  `load` with the document as target, then `pageshow` with `persisted` false.
  The document reports `visible` throughout. There is no background-tab
  simulation or page restoration from a back/forward cache.
- **Page timers in development builds.** `setTimeout` and `setInterval`
  take a function, a delay in milliseconds and optional arguments. The
  callback receives the page window as its receiver. Either `clearTimeout`
  or `clearInterval` cancels either type of timer. The interval keeps one
  handle across ticks. A timer scheduled at nesting level greater than
  five has a minimum delay of 4 ms. See the [HTML timer rules](https://html.spec.whatwg.org/multipage/timers-and-user-prompts.html#timers).
- **Frame callbacks in development builds.** `requestAnimationFrame(fn)`
  queues a one-shot callback. DashDOM targets a 16 ms delay from the
  first request in a batch. The callbacks share a timestamp and run in
  registration order with microtasks between them. A request made during
  delivery runs in a later batch. `cancelAnimationFrame(id)` can still
  remove a later callback from the current batch. This covers the
  [callback sequence](https://html.spec.whatwg.org/multipage/imagebitmap-and-animations.html#animation-frames)
  without layout, painting or display synchronization.
  `performance.now()` uses the same monotonic page clock at 0.1 ms
  resolution. `performance.timeOrigin` estimates the corresponding epoch
  time in milliseconds when the page bindings start.
- **Callback limits.** Each interval tick and frame request consumes one
  of the page's 512 tasks. Canceling a timer or frame frees its pending
  slot without refunding that task. The 32 pending slots are shared
  with other work. A quiet network does not mean these callbacks have
  finished. Wait for an element that indicates the answer is ready.
- **Idle work.** `requestIdleCallback` queues a cancellable task for the
  next available turn. Its `IdleDeadline` reports up to 50 ms remaining,
  or zero after the requested timeout. `cancelIdleCallback` can remove a
  pending callback. Normal task and execution budgets still apply. Idle
  work uses the non-graphical task loop and has no rendering or viewport
  signal. Wait for the desired content before extracting it because timers,
  fetches, imports and idle work can finish after `load`.
- **Cancellation.** The source engine supports `AbortController`,
  `AbortSignal.abort()`, `any()`, `timeout()`, `throwIfAborted()` and listeners
  registered with a signal. Fetch accepts a signal. XHR supports asynchronous
  GET and POST, abort, reuse, ready states 0, 1 and 4 and buffered responses.
  Streaming progress and synchronous XHR remain unsupported.
- **URL parsing.** Scripts can use `new URL(input, base)`,
  `URL.parse`, `URL.canParse`, component setters and a live `url.searchParams`.
  Pass an explicit absolute base for a relative input. Parsing and editing a
  URL do not issue a request or change the document address. Network rules
  still apply when a script uses the result.
- **Interaction.** Supports capture, target and bubble phases, one-shot and
  passive listeners, propagation controls, preventDefault,
  editable inputs, textareas, native selects, checkboxes, radios, links,
  submit buttons and simple URL-encoded GET/POST forms. Element attributes
  for click, input, change, submit, focus and blur run with `this` and
  `event` when scripts are enabled. String entries in `FormData` and
  `URLSearchParams` preserve repeated fields and order. Pass
  `new URLSearchParams(new FormData(form))` as the fetch body to submit
  URL-encoded fields. Multipart bodies and files are unsupported. Use a
  selector tied to completion to avoid partial results. A timed-out wait
  does not resubmit.
- **Limits of compatibility.** No complete DOM, browser event ordering, CSS
  rendering, shared frame contexts, service workers, arbitrary request headers or
  cross-document JavaScript location navigation.
  A click, press, select, edit or fill can trigger navigation within the same turn.
  Cross-document navigation from page startup, timers or network callbacks
  produces an explicit error.
  Unsupported scripts may
  stop a load. Some APIs are partial, including response objects, XHR,
  select state, timers and web storage. Large frameworks and pages that
  require unsupported script APIs can fail. Use an explicit scripts-off load
  for server-rendered content. There is no automatic fallback.

### Blobs and object URLs

Development builds support the [File API's Blob](https://w3c.github.io/FileAPI/#blob-section)
for immutable data in page memory. `new Blob(parts, {type, endings})` accepts
strings, buffers, views and other blobs. Strings use UTF-8. The default
`"transparent"` preserves line endings and `"native"` normalizes them for
the host. `size` and `slice(start, end, type)` use byte offsets. Each call
to `bytes()` or `arrayBuffer()` returns a fresh copy. `text()` decodes UTF-8
and strips one leading byte order mark from the selected range. The
8 MiB limit applies to both the input and the UTF-8 output after replacing
invalid sequences. `stream()` creates a new stream with its own reader
and cursor.

`URL.createObjectURL(blob)` registers the bytes in the current document.
Page `fetch` and asynchronous XHR can read that URL by GET without a
network request. The response includes `Content-Type` and `Content-Length`.
A single valid `Range` such as `bytes=2-5` returns status 206 and
`Content-Range`. Invalid or unsatisfiable ranges fail the
read. See [Fetch scheme handling](https://fetch.spec.whatwg.org/#concept-scheme-fetch)
and the [local implementation](../src/script/blob.js).

`URL.revokeObjectURL(url)` prevents future reads. A read already started
keeps its bytes. Replacing the document or closing the tab drops its URLs.
Other pages cannot use them, even at the same origin. On the development
branch, a [classic dedicated worker](#dedicated-workers) can use a
document's own JavaScript Blob. Other script loading and navigation
cannot use object URLs. Binary uploads remain unsupported for both fetch
and XHR.

### Web Storage

Each tab has separate `localStorage` and `sessionStorage` areas for each
origin. Scripts can use the `Storage` methods or named properties. The
two forms of access share one native store.

```js
localStorage.theme = "dark";
localStorage.getItem("theme");  // "dark"
Object.keys(localStorage);      // visible names
delete localStorage.theme;
localStorage.getItem("theme");  // null
```

`length` counts every stored key. `key(index)` uses a stable lexical order
and returns `null` outside the stored range. Prototype members take
precedence over names such as `getItem`, `length` and `constructor`. Use
`getItem` and `removeItem` for those names. They still count toward the
quota and are available to `key(index)`.

Visible names expose writable, enumerable, configurable string values.
Accessor descriptors and explicitly non-configurable named entries are
unsupported. Symbol properties stay on the page object. Each area accepts
at most 256 entries and 128 KiB of UTF-8 keys and values. A quota failure
raises `QuotaExceededError` and leaves the previous value intact.

Storage remains in memory by default. Only preferences selected in an
explicit origin-bound profile can survive a process restart. There is
no cross-tab sharing or storage-event delivery.

### WebSocket text messages

DashDOM v1.6.0 supports one active
[WebSocket](https://websockets.spec.whatwg.org/) per page. Read a
live update from the same origin and close as soon as it arrives.

```js
const feed = new WebSocket("/room");
feed.onopen = () => feed.send("board");
feed.onmessage = event => {
    document.querySelector("output").textContent = event.data;
    feed.close(1000, "done");
};
feed.onerror = () => {
    document.querySelector("output").textContent = "Live updates unavailable";
};
```

Relative URLs resolve against the document base. The client uses
`ws` on HTTP pages and `wss` on HTTPS pages. It requires the same host
and effective port. The HTTP equivalent must pass the process network
policy, origin allowlist and frame restrictions. The socket URL must pass
CSP `connect-src`, with `default-src` as fallback. Credentials in the
URL, fragments, redirects and automatic crawl connections are rejected.
The HTTP/1.1 upgrade uses the page cookie jar. Only a verified upgrade
can set cookies. The journal records the equivalent HTTP endpoint and
upgrade status, omitting query parameters and messages.

| Limit | Behavior |
| --- | --- |
| Lifetime | Five seconds including the handshake, callbacks and close |
| Text | 16 KiB UTF-8 per message, 32 messages and 64 KiB total per direction |
| Input | 128 KiB of frames after upgrade, up to 32 ping or pong messages |
| Close | Code 1000 or 3000 through 4999, reason up to 123 UTF-8 bytes |

Check `readyState` or wait for `open` before sending. `bufferedAmount`
tracks queued bytes. The receiver handles fragmented text and ping/pong.
Closing while connecting cancels the upgrade. An unsuccessful connection
or transport failure dispatches `error`, then `close` with code 1006,
an empty reason and `wasClean` set to false. An open connection keeps
the page busy, so wait for the answer or close the socket before waiting
for idle. Binary messages, subprotocols and extensions are unsupported.
See the [local browser comparison](results/web-api/#websocket-text-messages).

### Message channels and structured cloning

The development build supports [local message channels](https://html.spec.whatwg.org/multipage/web-messaging.html#channel-messaging)
inside one scripted document. Libraries can yield between units of work
and receive a message in a later turn.

```js
const {port1, port2} = new MessageChannel();
port1.onmessage = event => {
    document.querySelector("output").textContent = event.data.train;
    port1.close();
    port2.close();
};
port2.postMessage({train: "G24"});
```

- Assigning `onmessage` enables delivery. When using `addEventListener`,
  call `start()` to enable the queue. Each message is a separate task.
  Microtasks run between deliveries. Use an explicit readiness selector
  if a message updates the answer after network activity ends.
- Each port can hold 128 messages. Up to 128 deliveries can be ready
  across the page. One host task at a time schedules them under the
  normal page limits. A paused inbox does not keep the page busy.
- Closing a receiving port cancels its queued deliveries. Closing a
  sending port preserves messages already posted to the other endpoint.
  A transferred port starts paused at its destination. It retains its
  inbox and peer. Event listeners stay on the original object.
- `structuredClone(value, {transfer})` and port messages support primitives
  other than symbols, plain data objects, sparse arrays, maps, sets, dates,
  regular expressions, Blobs, ArrayBuffers and common typed views. Cycles,
  repeated references and shared backing buffers within a clone retain
  their relationships. Up to 16 document-local MessagePorts or whole
  ArrayBuffers may transfer in one operation. Functions, accessors on
  records, DOM nodes and unlisted ports are rejected.
- Each snapshot permits 512 visited values, 16 nesting levels, arrays
  of length up to 512, 16,384 UTF-16 code units of keys and string data,
  and 64 KiB of backing buffers. Blob storage uses the document's existing
  Blob limits. Oversize messages raise `QuotaExceededError`.
- These ports cannot cross tabs, frames or dedicated worker runtimes.
  SharedArrayBuffer, cross-window messaging and arbitrary platform
  objects are outside this subset. Dedicated workers retain their
  separate message format.

### Dedicated workers

DashDOM v1.6.0 can run one [classic dedicated worker](https://html.spec.whatwg.org/multipage/workers.html)
at a time in a separate QuickJS runtime. A page can send messages as
soon as it constructs the worker. For example, a page can total the
numbers in a list and display the result when it arrives.

```js
const job = new Worker("/total.js", {name: "inventory"});
job.onmessage = event => {
    document.querySelector("output").textContent = String(event.data);
    job.terminate();
};
job.onerror = () => {
    document.querySelector("output").textContent = "Could not calculate total";
};
job.postMessage([4, 6, 2]);
```

Serve `/total.js` from the same origin with a JavaScript MIME type.

```js
self.onmessage = event => {
    self.postMessage(event.data.reduce((sum, value) => sum + value, 0));
    self.close();
};
```

- On the development branch, `new Worker(URL.createObjectURL(blob))`
  can start a classic worker from the current document's registry. The
  Blob needs a JavaScript MIME type. Source bytes and decoded UTF-8 each
  have a 256 KiB limit. The constructor snapshots accepted bytes, so
  immediate revocation only prevents later uses. An unknown, revoked,
  disallowed or invalid Blob schedules one cancellable `error` event
  without reserving the live slot. A second eligible worker still throws
  `QuotaExceededError` while that slot is occupied.
- For HTTP workers the initial GET and every redirect must pass the page's network and
  same-origin checks. CSP selects `worker-src`, then `child-src`, then
  `script-src`, then `default-src` in each policy. The final response
  must be successful and fit in 256 KiB before and after UTF-8 decoding.
  Guarded button observations reject worker creation.
- The worker has its own global object, `self`, `name`, location fields,
  promises and message listeners. It has no DOM, storage, timers,
  network APIs, nested workers or `importScripts`. Module workers and
  shared workers are unsupported. The runtime shares the browser process.
- Each side can post 32 messages. A message is a snapshot of null,
  booleans, strings, finite numbers other than negative zero, dense arrays
  and plain records. Each snapshot fits in 16,384 UTF-16 code units as
  JSON, 512 values and 16 levels of nesting. Cycles, repeated object
  references, accessors and nonempty transfer lists are unsupported.
- The worker has an 8 MiB JavaScript heap limit, a 256 KiB stack limit,
  a 100 ms turn budget and five seconds total including the download.
  Loading and execution failures dispatch a generic `error` event.
  A live worker keeps the page busy. Use `close()` inside the worker to
  finish after posting replies or `terminate()` on the page to cancel
  pending work and discard further messages.

See the [paired message test](results/web-api/#dedicated-workers).

### Server-sent events

DashDOM v1.6.0 handles a bounded subset of
[server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html).
Listen for updates and close the subscription once you have an answer.

```js
const feed = new EventSource("/events");
feed.addEventListener("departure", event => {
    document.querySelector("output").textContent = event.data;
    feed.close();
});
feed.onerror = () => {
    document.querySelector("output").textContent = "Schedule unavailable";
};
```

The page can hold one active subscription. It makes a same-origin GET,
checks `connect-src` and rechecks redirect destinations. The response
must be HTTP 200 with `text/event-stream` and identity encoding.
Ordinary sessions apply their same-origin cookie policy. Scripted crawls
remain anonymous and apply their existing robots, pacing and request
limits. Reviewed button observations disallow event streams.

`onopen`, `onmessage`, `onerror` and named listeners run on the page's
event loop. Text is decoded as UTF-8. Consecutive data lines join with
newlines. `MessageEvent` includes `data`, `origin` and `lastEventId`.
`readyState` is 0 while connecting, 1 while open and 2 after closing.
Calling `close()` cancels the request and suppresses subsequent callbacks.
Waiting for network quiet includes the open stream.

| Per connection | Limit |
| --- | ---: |
| Total time including request setup, redirects and callbacks | 5 seconds |
| Response body | 64 KiB |
| Complete messages | 32 |

EOF, request errors and exhausted limits end the subscription with an
error event. There is no automatic reconnection, retry timer, cross-origin
access or `withCredentials: true` mode. Wait for the selected content
when the subscription can outlive the read. The
[loopback test](results/web-api/#server-sent-events) keeps the response
open until the browser has read the second message.

### Locale identifiers

DashDOM v1.6.0 supports a subset of [ECMA-402](https://tc39.es/ecma402/#locale-objects).
`Intl.getCanonicalLocales()` normalizes language tags, keeps the first
occurrence of each canonical tag and skips holes in array-like inputs.
`Intl.Locale` accepts a string, a string-convertible object or another
locale. Its options can override language, script, region, calendar,
collation, hour cycle, case ordering, numeric sorting and numbering system.

```js
Intl.getCanonicalLocales(["en-gb", "EN-GB", "fr"]); // ["en-GB", "fr"]
const local = new Intl.Locale("zh-TW", { hourCycle: "h23" });
local.maximize().baseName; // "zh-Hant-TW"
local.toString(); // "zh-TW-u-hc-h23"
```

`maximize()` and `minimize()` return new objects and retain Unicode
extension keywords. DashDOM uses ICU4X common locale data. Uncommon
tags may lack likely-subtag mappings or differ across ICU versions.
The parser accepts two- and three-letter language subtags. The limits
are 255 ASCII characters per input or canonical identifier and 256
array-like positions per call. Unsupported or over-limit tags raise `RangeError`.
Number and list formatting, language-sensitive comparison, segmentation,
locale week information and the full set of locale options remain outside
this subset.

### Localized dates and times

Use `Intl.DateTimeFormat` with or without `new`. The bound `format`
function returns a string. Use `formatToParts()` to read individual fields
without splitting a localized string on punctuation.

```js
const clock = Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London", hour: "2-digit", minute: "2-digit"
});
clock.format(Date.UTC(2026, 6, 1, 7, 25)); // "08:25"
clock.format(Date.UTC(2026, 0, 1, 7, 25)); // "07:25"
```

`Date.prototype.toLocaleString`, `toLocaleDateString` and
`toLocaleTimeString` share this formatter. The default zone is UTC.
Specify a named IANA zone to apply daylight saving at the instant being
formatted or a fixed numeric offset such as `+05:30`. Unknown zones
throw `RangeError`. Named zones have a narrower date range than
JavaScript's `Date` (roughly years −9999 through 9999).

The [ECMA-402 date formatter](https://tc39.es/ecma402/#datetimeformat-objects)
subset supports Gregorian fields, styles, hour cycles and up to three
fractional second digits. It matches 28 regional patterns, then falls
back by language, page preference and finally `en-US`. Check
`Intl.DateTimeFormat.supportedLocalesOf()` for language support and
`resolvedOptions()` for the selected settings. Field widths, uncommon
combinations and localized zone names can differ from a full ICU
implementation. Most zone labels fall back to a localized GMT offset.
Other calendars, flexible day periods and range formatting are unsupported.

### IndexedDB in a browser session

`indexedDB.open()` and `deleteDatabase()` return asynchronous requests. Handle
`upgradeneeded` to create and remove stores. An open connection can receive
`versionchange` and call `close()` to let a blocked upgrade or deletion finish.
Transactions run serially and accept new work in their creation turn and during
their request callbacks, including microtasks. A successful write request is
provisional until the transaction's `complete` event. Explicit aborts, uncanceled
request errors, thrown request handlers and failed quota checks roll back pending
writes.

The host binds storage to the original HTTP or HTTPS page origin, including
the port. Same-origin documents in the same browser session can reopen a
committed database. Other origins and independent tabs have separate state.
The data lives in memory, stays out of saved profiles and disappears when the
browser session ends.

- Read and write through `readonly`, `readwrite` and upgrade transactions.
  Supported store methods include `add`, `put`, `get`, `getKey`, `getAll`,
  `getAllKeys`, `count`, `delete` and `clear`.
- Use string or finite numeric keys, simple single-property key paths and
  optional auto-increment keys. Records may contain JSON scalars, dense
  arrays and plain objects. Use fresh objects for each branch. Cycles, shared
  references, accessors, binary values, dates, negative zero and non-finite
  numbers fall outside this subset.
- Cursors, indexes, compound paths, explicit transaction commits and
  `indexedDB.databases()` report `NotSupportedError`. Removing a store with
  pending requests is unsupported. Key ranges, cross-tab coordination, full
  structured cloning, event bubbling between database objects and durable
  disk storage remain outside this implementation. Listen for errors on
  individual requests and for `abort` on the transaction.

Per session the host allows up to 32 databases and 512 KiB, including up to
eight databases and 128 KiB per origin. Quotas count UTF-8 bytes in the
serialized database names and snapshots, including metadata. Each database
allows 16 stores of up to 256 rows. Names are limited to 128 UTF-16 units,
string keys to 256 and each input record to 16,384 serialized UTF-16 units,
512 values and nesting depth 16. A transaction can submit 64 requests. A
page allows 16 open connections, 64 queued opens or transactions and 128
pending store operations. Script time, heap and task budgets still apply.

### UTF-8 text codecs

`TextEncoder.encode()` returns a `Uint8Array`. `encodeInto(text, destination)`
writes whole Unicode scalar values into a `Uint8Array` and reports UTF-16 code
units read and bytes written. Both methods replace lone surrogates with U+FFFD
and accept at most 65,536 UTF-16 code units per call.

`TextDecoder` accepts UTF-8 labels, `ArrayBuffer` input and typed array or
`DataView` byte ranges up to 196,608 bytes per call. Use
`decode(chunk, {stream: true})` for each chunk and a final `decode()` to
flush an incomplete sequence. The decoder strips one leading byte-order mark
unless `ignoreBOM` is true. Malformed input produces U+FFFD or a `TypeError`
with `fatal` enabled. Only an unfinished character and the leading mark state
carry across chunks.

Unsupported encoding labels and oversized inputs raise `RangeError`. Existing
script time and memory limits still apply. Legacy encodings, `TextEncoderStream`
and `TextDecoderStream` remain outside this scope.

### Mutation observers

Page scripts can use `MutationObserver` with `observe`, `takeRecords` and
`disconnect`. The observer batches records in a microtask. Edits made
inside a callback can schedule another delivery. Calling `takeRecords()`
returns and drains that observer's current queue.

```js
const feed = document.querySelector("main");
const observer = new MutationObserver(records => {
    for (const record of records) {
        if (record.type === "childList" && record.addedNodes.length) {
            observer.disconnect();
            document.querySelector("output").textContent = "Updated";
            break;
        }
    }
});
observer.observe(feed, {childList: true, subtree: true});
```

Supported changes include child insertion, removal and replacement,
HTML insertion, reflected attributes, text and comment data. Use
`attributeFilter`, `attributeOldValue` or `characterDataOldValue` to
narrow the records or preserve previous values. Subtree matching follows
the current DOM. Observe shadow roots and template contents directly.
Node collections on a record are frozen arrays with an `item()` method.

Each document permits 128 observer-target registrations. Each attribute
filter accepts up to 64 names of at most 256 UTF-16 code units each.
The shared queue holds up to 1,024 records, 8,192 added or removed node
references and 262,144 UTF-16 code units of old text. Each individual
old value is limited to 64 KiB of UTF-8. Observation checks at most
1,024 ancestors and captures at most 4,096 children per list.
These limits raise an error. A replacement or HTML insertion can have
already changed the tree when its resulting child list exceeds a limit.

Current coverage excludes transient observation of removed subtrees,
namespace-aware attributes, native NodeList branding, and exact browser
record ordering for overlapping bulk moves. Observers use the existing
page execution and cancellation budgets.

See the [local observer and response cases](../benchmarks/compat/WEB_API.md)
for checks against Chrome, Edge and Firefox.

### Document content policy

DashDOM reads enforced `Content-Security-Policy` headers on HTML loads,
including crawls. It also reads `<meta http-equiv="Content-Security-Policy">`
in the document head. DashDOM applies those meta restrictions to the whole
document before scripts run. Each policy must allow an operation. New
document loads replace the previous policy.

| Operation | Directives checked in fallback order |
| --- | --- |
| Classic scripts, modules, inline script elements and import maps | `script-src-elem`, `script-src`, `default-src` |
| Inline event attributes | `script-src-attr`, `script-src`, `default-src` |
| Fetch and XMLHttpRequest | `connect-src`, `default-src` |
| Dedicated workers | `worker-src`, `child-src`, `script-src`, `default-src` |
| Form submission | `form-action` |
| Document base URL | `base-uri` |

For a worker using an [object URL](#blobs-and-object-urls), every
applicable worker source list must explicitly allow `blob:`. A CSP
sandbox must grant both scripts and same-origin access.

For fetch and XHR object URL reads, each applicable `connect-src`
list must explicitly include `blob:`. If a policy omits `connect-src`, its
`default-src` list applies when present. Neither `'self'` nor `*` grants
access to these URLs.

DashDOM checks HTTP(S) destinations at each network hop. It recognizes
`'self'`, `*`, HTTP(S) schemes and explicit HTTP(S) origins. Unknown source
expressions grant no access. Inline script elements may use a matching
nonce. `'unsafe-inline'` is ignored in a list that includes a nonce, script
hash or `'strict-dynamic'`. The `sandbox` directive can disallow scripts
and forms. Policy checks cannot expand the network policy or CORS permissions.

For external scripts, modules, fetch and XHR, an explicit HTTP(S) origin
may include a case-sensitive ASCII path made of letters, digits and
`/-._~`. A trailing slash permits a prefix. Other paths must match exactly.
DashDOM checks the path even after a redirect. Query strings and fragments
on the requested URL do not affect its path. An external classic script
served with `X-Content-Type-Options: nosniff` needs a recognized JavaScript
MIME type. Modules require one even without the header.

This implements part of [CSP Level 3](https://www.w3.org/TR/CSP3/).
Encoded source paths, subdomain patterns, hash verification, propagation of trust under
`'strict-dynamic'`, string compilation restrictions, reporting and full
sandbox semantics remain unsupported. A restricted page can behave
differently from a graphical browser. The limits are 16 policy lists and
32 KiB of policy text. Exceeding either blocks the operations in the table.

## Operator restrictions

The optional [origin allowlist](../integrations/isolation/ORIGINS.md)
applies to navigation, MCP and crawling. Repeat `--allow-origin ORIGIN`
for up to 64 HTTP(S) origins. The engine checks scheme, canonical host
and effective port. Reapplying `NetworkPolicy::with_allowed_origins` can
only narrow the list. Rust callers reusing a policy must explicitly
clone it. The CLI and MCP guarantees continue in 2.x. The
[static reader](RUST.md) has a separate Rust contract.

The local MCP broker adds [permitted tools and decision logs](../integrations/isolation/PERMISSIONS.md),
[disposable workers](../integrations/isolation/DISPOSABLE.md), administrator-defined
site assignments and [resource limits](../integrations/isolation/REPORT.md).
Settings are supplied when starting the broker. Individual calls cannot
change them. macOS supports CPU and file limits only. An independent
security review is still pending.

### DNS rechecks (source build)

By default each tab or crawl pins the validated addresses of each origin
for its lifetime. For a long-lived process, set a maximum interval between
checks when starting requests.

```sh
dashdom mcp --dns-recheck-seconds 300
```

Use 30–86,400 whole seconds. Rust callers can use
`NetworkPolicy::with_dns_recheck(seconds)`. On the first request after
expiry, DashDOM asks the system resolver again, checks every address
against the network policy and requires the same set as before. Order and
duplicates do not matter. Success replaces the transport for new requests.
An unavailable or changed answer stops the request. No expired connection
is used as a fallback. A later request can recheck the original set.
If the site has permanently rotated addresses, start a new session or
crawl. Existing requests can finish within their original deadlines.

This interval controls DashDOM's client cache. The operating system may
cache DNS answers independently. IP literals need no resolver lookup.

## Boundaries and limits

| Resource | Current policy |
| --- | --- |
| Network | HTTP(S) only, no URL credentials, no proxy, validate DNS answers and pin each origin. Private, local and special-use addresses blocked by default |
| Redirects and subrequests | Recheck each redirect. Classic scripts, fetch, XHR and form navigation require same origin, including redirects. Modules can opt into anonymous CORS. Normal links may change origin |
| HTTP limits | 10 redirects, 10 s connection timeout, 30 s per request including DNS and body, 30 s per navigation including external scripts, 8 MiB body and decoded text limit, 256 KiB request body |
| Binary bodies in development builds | 8 MiB per Blob or binary body, 4,096 parts per Blob, 128 live object URLs per document. The page heap and task limits also apply |
| Sessions | 32 named tabs, 32 cached origin clients per tab, 256 cookie writes per tab lifetime, 4 KiB each including replacements |
| Storage | Per origin per tab, in memory. Up to 256 keys and 128 KiB per storage area. Closing the tab clears both storage areas |
| DOM and JS | 100,000 initial nodes, 4 MiB mutation accounting budget, 64 script slots per document by default (1–256 for scripted crawls), 8 MiB total source including inline maps and module dependencies, 32 MiB QuickJS heap, 512 KiB JS stack |
| Scheduling | 300 ms interrupt deadline per JS turn including initial scripts (excluding module fetch time), 512 scheduled tasks per page, 32 pending at a time |
| Cancellation | MCP request cancellation interrupts waits and outstanding navigation. Closing a session cancels its outstanding operations. Replacing or dropping a page stops the worker and pending jobs |

The bundled browser API installer has a separate one-second startup
budget. The engine resets the deadline before running page code. Loading
the range module on first use counts against the active turn and page
heap limits. The script deadline is cooperative. Parsing, native
callbacks and allocations outside QuickJS have separate bounds.
The standard binary has no process-wide memory ceiling or built-in OS sandbox. A cancelled call cannot undo network
requests already sent or earlier page mutations. A failed navigation retains
the previous document, but requests may have updated cookies or storage.

No host filesystem, environment or process functions are installed in page
JavaScript. Common credential query keys, credential-like fragments and
password or sensitive input values are suppressed from normal output. This
cannot identify secrets a page prints in arbitrary text, URLs or labels.
Never give an untrusted site credentials. [Document policies](#document-content-policy),
SameSite semantics and CORS have limited support. Do not expose one
server as a shared multi-user service. `--allow-private-network` relaxes the
destination policy for every tab in that process and belongs only in a
controlled fixture environment.

The optional [worker integrations](../integrations/isolation/) run one
process per MCP session or Playwright page. Native workers run with the
launcher's OS permissions by default. On supported Linux x64 and ARM64 hosts,
`--linux-sandbox` adds filesystem, system call and resource restrictions.
The global `--https-only` option also rejects HTTP on
redirects, subrequests and crawl requests. The optional
[isolated reader](../integrations/isolation/#isolated-reads-on-linux)
uses this policy and a fresh sandbox for each static read.
On Windows, `--windows-job` sets process, user CPU and memory limits
and stops the worker when the broker closes its last handle. The worker
retains the account's file and network access.
Alternatively, `--image` starts a restricted local container with networking
off by default. These modes share the host kernel. They do not provide
full browser sandbox parity or a multi-user security boundary. See the
[deployment guidance](../SECURITY.md) before choosing a worker mode.

## Developer checks

The CLI, library and MCP server share `src/browser.rs`. See the crate example
in [src/lib.rs](../src/lib.rs). The lockfile pins dependency versions.
QuickJS bindings are MIT, ego-tree is ISC, html5ever and cookie_store are MIT or Apache-2.0,
tokio-util is MIT, and encoding_rs combines MIT or Apache-2.0 with BSD-3-Clause.
The package includes the project license and generated third-party notices.

The [stdio test](../tests/mcp_stdio.rs) communicates directly with the compiled
binary without using DashDOM internals or the server SDK. Set `DASHDOM_TEST_BIN`
to an absolute path to test an installed executable. The
[official SDK check](../examples/mcp-client/check.mjs) uses another client
implementation and verifies the standalone JSON CLI on a loopback fixture.

```sh
npm ci --prefix examples/mcp-client --ignore-scripts --no-audit --no-fund
pwsh -File scripts/package.ps1 -SkipBuild -CheckMcpSdk
```

Omit `-CheckMcpSdk` and the npm command for Rust-only checks. For the
separate Codex integration, run
`python3 -B scripts/check_codex.py target/release/dashdom`. This probe
uses a disposable profile with no model request. Pass `--client-archive FILE.tgz`
to use a native Codex CLI 0.177.4 npm archive. The probe checks the pinned
platform SHA-512 and extracts only the executable into the temporary
directory. CI runs it separately after the independent package checks.
It checks tool discovery, a two-field form workflow, text search, network
requests, session cleanup and app server exit. The test client is excluded
from the DashDOM package.

On Windows use `python`, append `.exe` to the binary path and use
`powershell -File scripts/package.ps1 -SkipBuild` or PowerShell 7. Packaging
checks the extracted archive and its MCP workflow before writing the archive
and checksum under `target/dist`. See [verification status](../PROGRESS.md).
