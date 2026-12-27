# DashDOM developer preview

DashDOM is a native Rust runtime for programmatic browsing. One engine powers
the `Browser` API, `dashdom navigate`, and `dashdom mcp`. Its compatibility
target is a useful subset of the web for automation. The project does not
implement a desktop browser or claim universal site compatibility.

## MCP contract

The local stdio server uses the [Rust MCP SDK](https://github.com/modelcontextprotocol/rust-sdk)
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

| Tool | Additional arguments | Result or effect |
| --- | --- | --- |
| `dashdom_navigate` | `url`, optional `language`, `javascript` | Load HTTP(S), run supported scripts by default and return a snapshot |
| `dashdom_snapshot` | None | Current snapshot with revision, source URL, HTTP status, title, text, language, direction and controls when present |
| `dashdom_changes` | `since` | Changed controls, removed references and changed text or title since a retained revision |
| `dashdom_extract` | `selector`, optional `limit` from 1 to 100, default 20 | Source URL and ordered elements with tag, text, and optional href and reference |
| `dashdom_fill` | `element_ref`, `value` | Set a field or select an enabled option by value and dispatch input and change |
| `dashdom_click` | `element_ref` | Dispatch click and run supported default actions including link or form navigation |
| `dashdom_click_link` | `element_ref` | Require a link before activation |
| `dashdom_wait` | `selector`, optional `text`, `timeout_ms` from 1 to 30000, default 5000 | Snapshot when a matching element exists and contains the requested normalized text |
| `dashdom_go_back`, `dashdom_go_forward` | None | Reload the corresponding URL using GET |
| `dashdom_close_page` | None | Stop page work and invalidate references, retaining history and session data |
| `dashdom_close_session` | None | Cancel outstanding operations and discard the tab and its state |

A snapshot includes up to 100 controls, 4,000 body characters, 512 title
characters and up to 20 enabled options per select. CSS extraction can also
locate controls outside the snapshot. Keep each reference opaque. Node
identity survives reordering. Detached nodes, references from other tabs
and references from earlier documents are rejected. Changes compare up to
eight distinct recently returned snapshots in the current document. An
unknown revision requires a new snapshot. There is no full mutation log.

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
  execution. History holds 50 URLs and truncates the forward branch after new
  navigation. History traversal refetches pages. There is no disk cache.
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
  legacy encodings. Script, fetch and XHR bodies use UTF-8. Explicit non-HTML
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
  Inline and same-origin external classic
  scripts execute in document order after parsing. The host drains promise
  jobs, dispatches DOMContentLoaded and load, then services one-shot timers,
  asynchronous GET/POST fetch and XHR, and client actions. Concurrent HTTP
  responses reenter the page independently. Wait for the desired content,
  since asynchronous work can continue after load. `--no-js` or
  `javascript: false` skips page scripts. Static controls can still use the
  internal event and default-action code.
- **Interaction.** Supports basic event listeners and bubbling, preventDefault,
  editable inputs, textareas, single-value selects, checkbox toggles, links,
  submit buttons and simple URL-encoded GET/POST forms. Element attributes
  for click, input, change, submit, focus and blur run with `this` and
  `event` when scripts are enabled. String entries in `FormData` and
  `URLSearchParams` preserve repeated fields and order. Pass
  `new URLSearchParams(new FormData(form))` as the fetch body to submit
  URL-encoded fields. Multipart bodies and files are unsupported. Use a
  selector tied to completion to avoid partial results. A timed-out wait
  does not resubmit.
- **Limits of compatibility.** No complete DOM, browser event ordering, CSS
  rendering, frames, ES module loader, service workers, arbitrary headers,
  keyboard simulation, full history API or JavaScript location navigation.
  A click or fill can trigger navigation within the same turn. Navigation
  from page startup, timers or network callbacks produces an explicit error.
  Unsupported scripts may
  stop a load. Some APIs are partial, including response objects, XHR,
  select state, timers and web storage. Large frameworks and pages that
  require third-party scripts can fail. Use an explicit scripts-off load
  for server-rendered content. There is no automatic fallback.

## Boundaries and limits

| Resource | Current policy |
| --- | --- |
| Network | HTTP(S) only, no URL credentials, no proxy, validate DNS answers and pin each origin. Private, local and special-use addresses blocked by default |
| Redirects and subrequests | Recheck each redirect. Scripts, fetch, XHR and form navigation require same origin, including redirects. Normal links may change origin |
| HTTP limits | 10 redirects, 10 s connection timeout, 30 s per request including DNS and body, 30 s per navigation including external scripts, 8 MiB body and decoded text limit, 256 KiB request body |
| Sessions | 32 named tabs, 32 cached origin clients per tab, 256 cookie writes per tab lifetime, 4 KiB each including replacements |
| Storage | Per origin per tab, in memory. Up to 256 keys and 128 KiB per storage area. Closing the tab clears both storage areas |
| DOM and JS | 100,000 initial nodes, 4 MiB mutation accounting budget, 64 classic scripts totaling up to 8 MiB, 32 MiB QuickJS heap, 512 KiB JS stack |
| Scheduling | 300 ms interrupt deadline per JS turn including initial scripts, 512 scheduled tasks per page, 32 pending at a time |
| Cancellation | MCP request cancellation interrupts waits and outstanding navigation. Closing a session cancels its outstanding operations. Replacing or dropping a page stops the worker and pending jobs |

The script deadline is cooperative. Parsing, native callbacks and allocations
outside QuickJS have separate bounds. No process-wide memory ceiling or OS
sandbox is provided. A cancelled call cannot undo already delivered network
requests or earlier page mutations. A failed navigation retains the previous
document, but requests may have updated cookies or storage.

No host filesystem, environment or process functions are installed in page
JavaScript. Common credential query keys, credential-like fragments and
password or sensitive input values are suppressed from normal output. This
cannot identify secrets a page prints in arbitrary text, URLs or labels.
Never give an untrusted site credentials. Full browser protections including
CSP, SameSite semantics and CORS are outside this preview. Do not expose one
server as a shared multi-user service. `--allow-private-network` relaxes the
destination policy for every tab in that process and belongs only in a
controlled fixture environment.

## Developer checks

The CLI, library and MCP server share `src/browser.rs`. See the crate example
in [src/lib.rs](../src/lib.rs). The lockfile pins dependency versions.
QuickJS bindings are MIT, ego-tree is ISC, html5ever and cookie_store are MIT or Apache-2.0,
tokio-util is MIT, and encoding_rs combines MIT or Apache-2.0 with BSD-3-Clause.
The package includes the project license and generated third-party notices.

The [stdio test](../tests/mcp_stdio.rs) communicates directly with the compiled
binary without using DashDOM internals or the server SDK. Set `DASHDOM_TEST_BIN`
to an absolute path to test an installed executable. The optional Codex probe
uses a fresh temporary configuration, the experimental Codex app server and
an isolated loopback site. It makes no model request.

```sh
python3 -B scripts/check_codex.py target/release/dashdom
pwsh -File scripts/package.ps1 -SkipBuild
```

By default, the probe uses Codex on PATH. Pass `--client-archive FILE.tgz`
to use a native Codex CLI 0.177.4 npm archive. The probe checks the pinned
platform SHA-512 and extracts only the executable into the temporary
directory. CI uses this mode through `scripts/package.ps1 -CodexArchive FILE.tgz`.
It requires all 12 tools and checks a two-field form workflow, network
requests, session cleanup and app server exit. The test client is excluded
from the DashDOM package.

On Windows use `python`, append `.exe` to the binary path and use
`powershell -File scripts/package.ps1 -SkipBuild` or PowerShell 7. Packaging
checks the extracted archive and its MCP workflow before writing the archive
and checksum under `target/dist`. See [verification status](../PROGRESS.md).
