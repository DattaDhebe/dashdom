# DashDOM releases

## [2.2.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.2.0) · 2027-01-02

- Load optional DOM wrappers, style and media APIs, forms, keyboard
  controls, abort signals and network clients on first use. The
  [21 groups](docs/ARCHITECTURE.md#javascript-startup) keep independent
  state per page. Constructor globals now use configurable accessors.
  Opening ten tabs used less private memory in four paired trials.
  Some pages took longer to open.
- Add a [mixed JavaScript test](docs/results/mixed-tabs/) covering Blob
  URLs, fetch, streams, DOM ranges and structured cloning alongside
  the active-tab checks. Both 450-tab trials completed. One of the two
  500-tab trials exceeded 1 GiB at revisit.

- Pages load response, stream, Blob, worker and request bindings on
  first use. Reading `fetch` remains cheap. Eight constructor globals
  now use accessor descriptors. The new [500-tab test](docs/results/active-tabs/)
  checks IndexedDB ownership, WebSocket cancellation and date formatting
  on every visit. Both Windows runs finished under 1,024 MiB.
- Public MCP checks now retain completed observations when the worker
  times out or disconnects. Interrupted runs exit unsuccessfully and
  receive no score. [Opt-in CI instructions](benchmarks/compat/README.md)
  cover the tested Linux package.

- Scripted pages now load IndexedDB, WebSocket and localized date
  formatting on first use. Direct reads preserve constructor identity.
  The new getters change what property descriptor inspection returns.
  [Paired Windows runs](docs/results/on-demand-apis/) measured less
  memory on pages that skipped these APIs.

- Web components receive `slotchange` when scripts edit assigned
  children or visible fallback content. Events follow mutation
  observers and stay inside the shadow tree. The [16 browser
  checks](docs/results/slot-events/) cover batching, listener edits,
  moves and reassignment in open and closed roots.

- The initial document parser recognizes open and closed declarative
  shadow roots. A custom element can update its server-rendered content
  in place or reclaim a matching root with `attachShadow` once. The
  [local comparison](docs/results/declarative-shadow/) includes 12
  browser checks and a Lit example with an MCP click.

- Page scripts can read literal custom properties from embedded
  `html` and `:root` rules when the page policy permits the style
  block. Inline priority, slot inheritance and changes to `style.media`
  are reflected in computed values. The [GOV.UK Frontend checks](docs/results/service-navigation/)
  improved from two passes to four without external stylesheet requests.

- Navigation now starts at most two Tokio workers by default and MCP
  starts at most eight. Explicit worker settings and crawl scheduling
  retain their existing behavior. Setup skips runtime startup. The DOM
  reserves space for element handles before indexing the page.
  [Ten-tab comparisons](docs/results/runtime-pools/) measured lower
  private memory at open. Timing differences were inconclusive.

- The Cargo source archive includes the browser's JavaScript modules
  and the Rust static reader example. Linux CI builds the archive
  offline to catch missing runtime files.

- A document can now schedule work with `MessageChannel` and transfer
  local ports or ArrayBuffers. `structuredClone` preserves cycles, repeated
  references and shared views within a snapshot. The [five local cases](docs/results/message-channels/)
  passed in DashDOM, Chrome, Edge, Firefox and WebKit. Pinned React
  used its message scheduler during both mounting and hydration.

- Pages can use a classic worker backed by a JavaScript Blob owned by
  the current document. Revoking the URL after construction preserves
  the worker's source. Blocked object URLs deliver independent error
  events without using the live worker slot. [Four local cases](docs/results/worker-blobs/)
  passed on the development build and four reference browsers.
- The [website study](docs/results/scripted-preflight/) can rehearse
  one scripted read before registration. Reviewers can define bounded
  class-based selectors. The reference broker preserves an inline
  disposition on a JavaScript resource while continuing to refuse downloads.
- The Windows [weekly status check](benchmarks/compat/SEVEN_DAY.md)
  verifies the driver identity alongside the checkpoint. A host restart
  ended the [earlier trial](docs/results/v2.1.1/week-interrupted.md).

- Pages now load the range module on first use. [Four 500-tab trials](docs/results/selection-reads/on-demand/)
  recorded lower working memory at initial open in both comparisons.
  Peak memory varied. First use preserves promise callback order.
- Page scripts can select text across elements, edit a live range and
  parse HTML at the insertion point. [Selections](docs/SPEC.md#dom-ranges-and-selections)
  track character edits and node moves independently in each document.
  The agent setup page now leaves both command lines selected when a
  clipboard write fails in a browser without layout. The [comparison](docs/results/selection-reads/)
  covers four workflows and 560 positions across five browsers.
- Rejected HTML replacements preserve the previous children, focus and
  document base. Moving a child before itself now updates live ranges
  and reports both the removal and insertion to mutation observers.

- Pages can now show a text alternative when audio or video cannot
  play. [Media elements](docs/SPEC.md#media-fallback-text) report
  unsupported formats and reject playback through a promise without
  downloading the clip. [Three local tasks](docs/results/media-fallback/)
  compare the resulting text across five browsers.
- Page scripts can build a document in a connected [inline frame](docs/SPEC.md#inline-iframe-documents),
  write HTML in pieces and copy the result into the main page. The
  [five local comparisons](docs/results/frame-reads/) include a click
  and frame removal. Child scripts stay inert and frames make no
  network requests.
- The [website dashboard](https://dattadhebe.github.io/dashdom/compatibility.html?run=5a448ef)
  now shows which sites changed outcome between comparable runs.
  The [ninth Linux study](docs/results/web-reads/#development-build-5a448ef)
  found 17 clean and 48 partial matches. All 65 phrases were present
  in the original HTML.
- Page scripts can format [Gregorian dates and times](docs/SPEC.md#localized-dates-and-times)
  with `Intl.DateTimeFormat` and the three `Date.toLocale*` methods.
  [Five local checks](docs/results/date-reads/) cover UTC, daylight saving,
  a calendar rollover and a click that changes the displayed zone.
- A failed background callback now reports its error before a crawler
  can read a readiness marker set in the same callback. Errors from user
  actions still go to the caller and leave the page usable.

- Preserve original bytes for Fetch and XMLHttpRequest reads, including
  embedded zeros and invalid UTF-8. Fetch responses support `bytes()`,
  `arrayBuffer()` and `blob()`. Scripts can use `for await` on readable
  streams and opt out of cancellation on early exit.
- Add [Blob and document-local object URLs](docs/SPEC.md#blobs-and-object-urls)
  with slicing, revocation and single-range GETs. The
  [binary timetable and ticket preview](docs/results/blob-reads/) now
  pass alongside the text control. Large whole-body reads use the
  native UTF-8 decoder within the existing page and byte limits.

- Page scripts can inspect a limited set of response headers through
  Fetch and XMLHttpRequest. Both [Angular HTTP backends](docs/results/framework-clients/)
  now return the expected timetable after a lazy import.
- Added `TreeWalker`, `NodeFilter`, `CSS.escape()`, `hasAttributes()` and
  `getAttributeNames()`. [Lit HTML 3.3.3](docs/results/framework-clients/#lit-html-333)
  can render and update a template on click.
- Added [HTML dialogs](docs/SPEC.md#html-dialogs) with focus restoration,
  cancelable close requests and `method="dialog"` form submission. Agent
  actions respect the top modal even with a saved control reference.
  Closed dialogs no longer contribute snapshot text or controls.
- Add `setInterval`, `clearInterval`, `requestAnimationFrame` and
  `cancelAnimationFrame` to page scripts. Frame callbacks share a
  monotonic clock with `performance.now()`. Canceling timers frees
  pending slots immediately. The [Vue transition test](docs/results/scheduled-callbacks/)
  now reaches the expected text in both strict and recovery modes.
- A crawl with `--javascript --recover-scripts` can now finish after
  eligible timer, frame and idle callback exceptions. The [jQuery ready test](docs/results/jquery/#independent-ready-handlers)
  recovered both answers with one exception each. Strict reads still stop.
- The [compatibility dashboard](https://dattadhebe.github.io/dashdom/compatibility.html)
  shows when a reported JavaScript failure occurred if the run recorded
  whether the page finished initialization.
- Page scripts can parse HTML with `DOMParser`, create a separate HTML
  document and copy or move nodes into the page. `compareDocumentPosition`
  follows the current tree order. The [jQuery check](docs/results/jquery/)
  now passes with 3.7.1 and 4.0.0. XML parsing remains unsupported.
- The [concurrency test](benchmarks/compat/SCALE.md) now accepts
  `--javascript`. A [Windows trial](docs/results/page-startup/#500-simultaneous-tabs)
  checked 500 live scripted tabs across 20 processes on one machine.
- QuickJS starts cycle collection at 1 MiB and adapts the threshold as
  pages run. The 32 MiB heap limit stays in force. The [paired comparison](docs/results/page-startup/)
  recorded 64/64 public checks and slightly higher sampled memory.
- Scripts can use [media queries and live styles](docs/SPEC.md#desktop-media-and-style-queries)
  to choose a theme and read inline declarations. The fixed desktop
  profile has no layout or external stylesheet processing.
- Anchors and image map areas expose [URL components](docs/SPEC.md#link-url-components)
  that follow the document base. A [local Rust Book check](benchmarks/compat/#rust-book-navigation-and-theme)
  verifies the active chapter and theme after JavaScript runs.
- The endurance verifier rejects incomplete rounds, fixture errors
  and inconsistent sample counts. Earlier startup studies replay only
  when their recorded bytes match the archived digests.

## Unreleased

## [2.1.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1) · 2026-12-31

- Classic scripts can read `document.currentScript`. Blocking scripts in
  the original page can write complete HTML fragments with
  [`document.write()` and `document.writeln()`](docs/SPEC.md#writing-html-from-a-classic-script).
- CLI and MCP Markdown previews include more records and reserve space for
  visible form results, status messages and alerts. The JSON overview and
  article pagination keep their existing limits.
- The [Windows release](docs/results/v2.1.1/) passed all 64 checks in the
  [eight-URL MCP comparison](https://dattadhebe.github.io/dashdom/results/mcp-reads/),
  up from 52 in v2.1.0. Writes require complete fragments. Scripts in written
  HTML remain inert. Markdown is still a bounded preview.

## [2.1.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.0) · 2026-12-30

- Set `crawl --javascript --max-scripts N` to allow 1–256 scripts per
  page. Initial scripts, imports and scripts added later share the budget.
  The default remains 64. Request, task and memory limits stay the same.
- Reject oversized initial script lists before fetching any script.
  A nondefault limit appears in the crawl report and export checkpoint identity.
- With [partial reads](docs/CRAWLING.md#partial-reads) enabled, count ordinary
  module evaluation errors against the existing 64-exception cap. Other
  scripts can still update the page after a rejected top-level `await`.
  Module syntax errors and uncaught dynamic import failures remain fatal.

See the [upgrade guide](docs/MIGRATION.md#upgrade-to-210) for Rust callers
and checkpoint reuse. Strict reads and MCP keep their previous defaults.
Complete Playwright support, independent isolation review, seven-day
stability and a representative 2,000-workflow study remain open.

## [2.0.2](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.2) · 2026-12-30

- Compile the bundled browser APIs once when multiple tabs start
  together. If compilation fails, another tab can retry. Every page
  keeps a separate QuickJS runtime and heap limit.
- Skip the unused initial snapshot and history copy during scripted
  crawls. Startup errors still reach the caller before the wait begins.
- Encode DOM results and errors directly into the JavaScript response,
  avoiding an intermediate copy of the full JSON tree.

The [upgrade guide](docs/MIGRATION.md#upgrade-to-202) covers the unchanged
CLI and MCP behavior. Full Playwright coverage, independent sandbox review,
seven-day stability and the 2,000-workflow study remain open.

## [2.0.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.1) · 2026-12-30

- Fix [partial reads](docs/CRAWLING.md#partial-reads) when a blocked
  or missing static dependency prevents a later module from running.
  Repeated references reuse the cached failure.
- Continue startup listener delivery after ordinary errors in recovery
  mode. Classic scripts and listeners share a 64-exception budget.
- Include delayed script failures and listener exceptions in issue counts.
  An existing crawl may now report a partial result where it previously
  reported a clean one. See the [upgrade guide](docs/MIGRATION.md#upgrade-to-201).

Normal navigation and MCP stay strict. Module syntax and evaluation
errors can still stop the page. Full Playwright and sandbox coverage,
independent review, seven-day stability and 95% website compatibility
remain unverified.

## [2.0.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.0) · 2026-12-30

Existing CLI and MCP integrations keep the [1.x contract](docs/STABILITY.md).
This release adds a small Rust interface and optional host tools for running
multiple static readers. A local installation still runs on its own.

- Run pending custom element definition handlers before promise jobs
  from constructors and lifecycle callbacks. The [four timing checks](docs/results/web-api/#definition-timing)
  now agree with Chrome, Edge and Firefox.
- Embed a [Rust reader](docs/RUST.md) with a fixed HTTPS origin and a
  bounded text window. The [2.x guarantee](docs/RUST.md#compatibility-in-2x)
  covers this interface. Pin other Rust internals to a tested revision.
- Connect [Go](integrations/go/) and [Java](integrations/java/) applications.
  [Replay the original clients](docs/STABILITY.md#replay-the-v100-clients)
  to test an existing Python or Node application before switching workers.
- [Coordinate named resources](integrations/cluster/) in an in-memory
  queue with workspace roles, quotas, per-origin limits, retention and
  usage counters. Workers start fresh with JavaScript disabled.
- [Resume unclaimed reads](integrations/cluster/#recover-a-stopped-queue)
  with an optional SQLite journal. Unconfirmed reads occupy a concurrency
  slot until lease expiry. Recovery marks outstanding claims lost.
- Run a [container worker](docs/results/worker-85e66ea/) or adapt the
  [Kubernetes example](integrations/cluster/deploy/). The Linux test
  used an offline container. Live multi-host orchestration, automatic
  failover and interactive session transfer remain unverified.
- Require a [human decision](integrations/workflows/APPROVALS.md) in the
  host before a named button action on a separate interactive tab.

The [100-site read study](docs/results/web-reads/#v20-preview) found 18
clean and 33 partial matches. Each matched phrase was present before scripts ran.

The [500-tab trial](docs/results/static-sessions/) ran on one Windows
host. The [six-browser comparison](docs/results/engine-4275478/) used
a development build and local pages. The 50 ms and 5 MiB targets, seven
days of continuous operation and a 95% success rate across 2,000 website
workflows remain open. Playwright support is partial. OS restrictions
vary and independent review is pending.

## [1.9.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.9.0) · 2026-12-30

This release improves recovery and build verification. It preserves the
CLI and full MCP contract. The [Windows comparison](docs/results/engine-8fd8e8d/)
tested the queued button fix on a development build.

- Resolve immediate named button clicks on the page worker to prevent
  a timer from invalidating the lookup before dispatch. Preserve explicit
  revisions and reject intervening route changes.
- Check the [seven-day trial plan](benchmarks/compat/SEVEN_DAY.md)
  and validate worker identity at startup. CI runs only a short smoke test.
- Bound shutdown in the Python and Node.js clients. Reject late work
  and stop the read pool when a worker cannot be retired. Review the
  [migration guide](docs/MIGRATION.md) before upgrading.
- Generate a reproducible CycloneDX inventory of locked Rust sources.
  Require [signed provenance](docs/DEVELOPMENT.md#source-inventory-and-signed-provenance)
  for primary downloads in the tagged release workflow.
- Compare a second link of each Windows executable with the first.
  The earlier [v1.5.0 comparison](docs/results/rebuilds/v1.5.0/)
  had differences on Windows x64 and ARM64.

The 1,000-session test covered ten rounds on one host. Continuous
seven-day operation, 1,000 representative website workflows, independent
review, full Playwright coverage and uniform OS confinement remain open.

## [1.8.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.8.0) · 2026-12-30

Use the [local developer tools](integrations/devtools/) to inspect
what happened during one session. Existing MCP calls retain their
default response shapes.

- [Inspect a local session](integrations/devtools/) with the optional
  Python recorder. Follow completions as JSON lines, review a request
  waterfall and light DOM samples offline, or export OTLP JSON.
  Console entries include levels and argument counts only.
- Verify [compatibility reports](docs/compat-summary.md) and compare
  Windows browser studies or hosted release measurements in
  [benchmark history](docs/history.html).
- Inspect the current DOM structure, request durations and console
  summaries through [optional fields](docs/SPEC.md#inspection-options).
  The [Windows comparison](docs/results/engine-113c270/) left them off.

The recorder samples completed operations and a bounded part of the DOM.
Process sampling covers Linux and Windows. OTLP export writes to disk.
Playwright coverage, platform isolation and the broader public website
study remain open. An independent security review is pending.

## [1.7.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.7.0) · 2026-12-30

Use `dashdom setup --agent all` to preview project settings. For one
read at a time, the new reader starts fresh and disables JavaScript.
Existing browser clients keep their CLI commands and 22 MCP tools.

- Preview or create [project MCP settings](docs/CLIENTS.md#project-setup)
  for Claude Code, Codex, Cursor, Gemini CLI and GitHub Copilot in VS Code.
  Setup defaults to a [static reader](docs/SPEC.md#native-reader) with a
  fresh browser per request. Existing `dashdom mcp` calls keep all 22 tools.
- Install the Python SDK from a platform wheel or the Node SDK from the npm archive.
  The Node client includes TypeScript declarations. Both SDKs support
  exact origin restrictions and HTTPS-only requests.
- Retry stale text reads, prevent duplicate clicks within a client and
  validate [static read plans](integrations/workflows/) before replay.
- Connect [framework tools](integrations/frameworks/) for LangChain,
  LlamaIndex, CrewAI and AutoGen. Ollama and n8n have local protocol tests.

The [Windows comparison](docs/results/engine-9831804/) used a development
build. Setup creates missing files only. Codex discovered the tools in
a live host check. The other generated configurations still need host
testing. Full Playwright support, platform isolation and independent review
remain open. The 100-site audit does not establish 90% compatibility.

## [1.6.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.6.0) · 2026-12-30

The [web API study](docs/results/web-api/) found agreement on 73 of 74
local cases across four engines. Chrome and Edge differed on custom
element callback order. The [Windows comparison](docs/results/engine-679d0c7/)
and [matched cost tests](docs/results/web-api/cost/) used development
builds. The core CLI and full MCP contract remain unchanged.

Limits include one active connection of each supported type per page,
text-only WebSockets, no EventSource reconnect, classic workers only and
session-local storage. Framework coverage, full Playwright support,
independent isolation review and 90% public website compatibility remain open.

- Exchange [WebSocket text messages](docs/SPEC.md#websocket-text-messages)
  on one same-origin connection per page. Handle open, message, error
  and close events, and cancel pending connections. Automatic crawls
  keep sockets disabled.

- Run one [dedicated worker](docs/SPEC.md#dedicated-workers) per page
  at a time. Queue messages during startup, exchange snapshots with a
  same-origin classic script and terminate it from the page. Each worker
  has its own bounded QuickJS runtime.

- Read [server-sent events](docs/SPEC.md#server-sent-events) incrementally.
  Each page supports one active same-origin stream. The reader delivers
  named messages, preserves event IDs and stops on `close()` or a limit.
  It never reconnects automatically.

- Normalize [language tags](docs/SPEC.md#locale-identifiers) with
  `Intl.getCanonicalLocales()` and `Intl.Locale`. Expand or minimize
  likely subtags and preserve Unicode options across transformations.

- Store JSON records in a bounded, [in-memory IndexedDB](docs/SPEC.md#indexeddb-in-a-browser-session)
  database. Upgrade a schema, run serialized transactions and roll back
  failed writes. Data stays in its browser session and origin.

- Let [SPA routers](docs/SPEC.md#single-page-navigation) wrap
  `History.prototype` and share the active state with `PopStateEvent`.
  Fragment changes after a second `#` now trigger `HashChangeEvent`.

- Use [Web Storage](docs/SPEC.md#web-storage) through property names or
  methods. Both paths respect the same per-origin quota.
- Encode and incrementally decode [UTF-8](docs/SPEC.md#utf-8-text-codecs).
  Read buffered Fetch text in chunks with `response.body.getReader()`.
  Network delivery still completes before the first read.

- Register [autonomous custom elements](docs/SPEC.md#autonomous-custom-elements)
  and observe connection, removal and attribute changes. Existing nodes
  keep their listeners when their definition arrives.

- Use [`import.meta.resolve()`](docs/SPEC.md#javascript-modules) to
  resolve module names without downloading code. Relative and scoped
  imports use the final URL of a redirected module.

- Observe DOM edits with [MutationObserver](docs/SPEC.md#mutation-observers).
  Read attribute and character data changes, drain pending records or
  disconnect an observer. Delivery uses the existing page microtask queue.
- Clone a buffered Fetch response to read it twice. Reading the same
  non-null body again now rejects with `TypeError`. The [local comparison](docs/results/web-api/)
  checks this behavior against three browsers.

## [1.5.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.5.0) · 2026-12-30

This version adds scheduling controls for parallel reads and crawls.
The [short Windows trial](docs/results/engine-991a76e/) passed 1,000
sessions in ten rounds. The [first 24-hour attempt](docs/results/engine-5c0e7ed/#endurance)
on an earlier development build stopped after two failed revisits.
The 24-hour and 300-workflow targets remain open.

- Check 100 simultaneous sessions with a [loopback endurance test](benchmarks/compat/SOAK.md).
  Verify the duration, executable, peak memory, hourly release samples
  and clean shutdown before counting a full day.
- Run static crawls on [multiple HTTPS sites](integrations/clients/CRAWL_POOL.md)
  concurrently. Set limits per domain and across the batch, keep exports
  separate and resume unstarted work.
- Schedule independent static or scripted reads in an optional
  [Python worker pool](integrations/clients/READ_POOL.md). Limit queued
  work and per-origin concurrency, close each tab and retire idle workers.
- Reuse compiled selectors across pages in a crawl. Skip extra link
  and control fields when only text is requested.
- Feed large decoded HTML documents to the parser in 32 KiB chunks.
  Check the node limit between chunks and release the input buffer
  before indexing the document.
- Reduce the [cached JavaScript installer](docs/ARCHITECTURE.md#javascript-startup)
  by omitting the built-in methods' source and debug locations. Page
  scripts and modules keep their own source.
- Allow requests on a warm origin to proceed while a separate HTTP
  client is waiting for DNS resolution.
- Set [a DNS recheck interval](docs/SPEC.md#dns-rechecks-source-build)
  for long sessions. If the original address set changes, the request
  stops before connecting.
- Opt in to [conditional static reads](docs/SPEC.md#conditional-static-navigation-source-build)
  in the same tab. Reuse an explicitly public document only after the
  server confirms its strong ETag.
- Classify a robots denial on the initial URL even when the worker returns
  before starting JavaScript. Keep denied tasks in the study denominator.
- Observe [one reviewed button](docs/CRAWLING.md#one-reviewed-button-source-build)
  on a single document. Verify its initial state, close the network before
  dispatch and compare the settled answer with Chrome, Edge and Firefox
  using the [study collector](benchmarks/compat/COLLECT_ROSTER.md).

The [1.x contract](docs/STABILITY.md) still covers the CLI and 22 MCP
tools. The full Playwright API, the website compatibility target and
independent isolation review remain open. See [measured performance](docs/BENCHMARKS.md)
for build-specific timing and memory figures.

## [1.4.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.4.0) · 2026-12-30

- Follow [sitemaps, pagination and canonical hints](docs/CRAWLING.md)
  within a single origin. Narrow requests further with `--path-prefix`.
  Require an explicit robots response on request.
  Slow future requests after HTTP 429 and 503 with `--adaptive`.
- Export a crawl in order to JSONL, CSV or Markdown. Resume in a new
  directory after checking the saved output prefix and current robots rules.
  Query URLs are excluded from resumable crawls.
- Extract articles, tables, JSON and JSON-LD. Validate a bounded subset
  of JSON Schema locally. No remote context resolution is performed.
- Omit a data block if export would change a number's decimal value.
  Keep the incomplete page in changed-only exports without a fingerprint.
- Promote pending destinations reached by a shorter redirect path so
  that pages within the depth limit stay reachable after a restart.
- Compare fingerprints with a previous crawl, identify duplicate content
  and optionally omit unchanged records. Eligible pages are still fetched
  to discover links. A missing page does not establish deletion.
- Report an explicit CDP navigation commit before child-frame completion
  and load events. The native page still runs initial scripts before the
  bridge receives the committed document.

## [1.3.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.3.0) · 2026-12-30

- Limit HTTP(S) destinations with repeatable `--allow-origin` options for
  CLI reads, MCP and crawls. Existing private-address and document
  restrictions still apply. Rust callers reusing a `NetworkPolicy` now
  need to clone it.
- Add [site assignments](integrations/isolation/ORIGINS.md), disposable
  workers, tool allowlists and bounded permission logs to the local MCP
  broker. Sessions on the same connection share a trust boundary.
- Verify [worker budgets](integrations/isolation/REPORT.md) on Linux and
  Windows and add macOS CPU and file limits. The ordinary executable
  retains host permissions. An [independent review](integrations/isolation/REVIEW.md)
  remains pending.
- Match explicit content-policy paths for scripts and connections.
  Require a JavaScript MIME type on classic scripts with `nosniff`.
  Limit trusted browser API initialization separately from page scripts.
- Record [six-platform checks and matched Windows benchmarks](docs/results/engine-20b7a85/).
  The development build completed all 1,600 measured tasks. These local
  tasks cannot establish general website compatibility.

## [1.2.1](https://github.com/DattaDhebe/dashdom/releases/tag/v1.2.1) · 2026-12-30

- Supersede the [v1.2.0 tag](https://github.com/DattaDhebe/dashdom/actions/runs/52601347819),
  which stopped before publication. Publish replacement execution contexts
  before waiting for the old child sessions to close. The regression checks
  that each action sends one POST and exposes the new document and title.
- Exercise a [fixed set of 117 Playwright operations](integrations/cdp/matrix/)
  in Python and Node.js. Both passed 115 checks. The [two gaps](docs/results/playwright/)
  involve protected data attributes and the order of commit and load notifications.
- Keep HTML defaults separate from edited input values. Read filtered live
  markup, use scoped label activation and improve text and accessibility
  assertions. Support held Shift and bounded custom event dispatch.
- Report redacted GET redirects, delayed same-document navigation and
  child-frame requests. Add bounded [same-origin frames](integrations/cdp/matrix/FRAMES.md)
  and isolated popups from explicit clicks. Storage stays separate.
- Give trusted JavaScript binding setup its own bounded initialization step.
  Preserve the page script execution budget and report binding setup failures.

## [1.1.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.1.0) · 2026-12-30

- Clone template content and move document fragments. Traverse element
  siblings and create unprefixed SVG and MathML elements. Read and update
  open or closed shadow trees from page scripts with named slots and
  retargeted events.
- Load dynamically inserted same-origin classic scripts. Handle readiness
  events, idle callbacks and late script completion. Test hydration in
  React and Vue and route changes in [Angular and Next.js](tests/spa/).
- Check form constraints, respect submitter overrides and preserve
  keyboard modifiers. Add optional named-control waits and exact-text
  waits to the existing MCP tools.
- Add [CSS extraction and static controls](docs/CRAWLING.md) to the
  crawler. Honor request rates. Allow opt-in recovery from individual
  classic script failures and report incomplete execution separately.
- Add [public read evidence](docs/results/web-reads/), [local action
  checks](benchmarks/compat/INTERACTIONS.md) and a [ten-session
  test](benchmarks/compat/SESSIONS.md). The source launcher also supports
  isolated Linux reads on x64 and ARM64.

The public website target remains unverified. MCP snapshots do not
traverse shadow trees. Dynamic module elements, graphical rendering,
complete Playwright coverage and comprehensive sandboxing remain outside
the verified feature set. The [development benchmark](docs/results/engine-5fd2016/)
measured 142.9 ms per 20 tasks and 8.4 MiB sampled private memory,
above the proposed 75 ms and 7 MiB targets.

## [1.0.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.0.0) · 2026-12-29

- Define [1.x compatibility](docs/STABILITY.md) for CLI and MCP clients.
  Existing v0.9.0 calls require no migration. CI checks the 22 input
  schemas and selected outputs on Linux, macOS and Windows.
- Resolve labels, titles, alternate text, placeholders and test IDs
  across batches in the [Playwright bridge](integrations/cdp/SELECTORS.md).
  Locator unions preserve order and remove duplicates.
- Verify actual Windows job limits and inspect Docker workers before use.
  Rebuild the [optional worker image](integrations/isolation/) and use
  the matching launcher. Incompatible configurations stop startup.
- Support live element child replacement, insertion and movement, with
  focus cleanup and DOM errors for invalid edits. Add JavaScript checks
  that compare script-enabled output against a script-disabled control.

## [0.9.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.9.0) · 2026-12-29

- Let Playwright pages progress independently. Find roles and text on
  large pages and observe fetch and XHR completions with standard events.
- Add `dashdom_workflow` and `dashdom_network` to MCP, with helpers in
  the Python and Node.js clients. The source server now exposes 22 tools.
- Support abort signals, cancelling fetch and XHR, and clearing pending
  timers. Exercise cancellation and four more JavaScript workflows in
  the [local compatibility suite](benchmarks/compat/).
- Save crawler progress after each committed attempt and allow bounded
  retries of transient document failures. Rust callers constructing
  `CrawlSettings` directly should add `retries: 0` to keep the prior behavior
  or use `..Default::default()`. The CLI defaults to zero retries.

## [0.8.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.8.0) · 2026-12-29

- Add `dashdom_history`, the twentieth MCP tool. List redacted entries,
  navigate by stable ID and reload without losing forward entries.
- Support native [Playwright history](integrations/cdp/PLAYWRIGHT.md),
  scoped locator chains, ARIA assertions and more live select properties.
- Run dynamic option constructors, insertion, removal and form submission
  on the same DOM. Exercise the setup pages in English and Spanish.
- Enforce optional [Windows worker limits](integrations/isolation/#native-windows-jobs)
  before MCP initialization and bound replies in both Python launchers.
- Record first attempts and coverage separately in the [site audit](docs/results/site-audit/).
  Add [build provenance](docs/DEDICATED_LINUX.md) to the dedicated benchmark
  procedure. Physical hardware measurements are still pending.

## [0.7.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.7.0) · 2026-12-29

### Browser automation and isolation

- Add `dashdom_interact`, the nineteenth MCP tool. Focus or blur a control,
  select text and edit at the caret. Respect canceled input and focus changes.
  Playwright clients can type, insert Unicode text, use editing shortcuts and
  query with [bounded XPath and regular expressions](integrations/cdp/SELECTORS.md).
- Add an opt-in [Linux x64 sandbox](integrations/isolation/#native-linux-sandbox)
  with restricted file access, system calls and resource use. The
  [architecture diagram](docs/ARCHITECTURE.md) compares worker modes.
- Add offline verification of paired hardware measurements and their
  evidence files. A dedicated Linux run remains pending.

- Use [native Playwright locators](integrations/cdp/PLAYWRIGHT.md) over CDP
  for common reads, form actions, waits and assertions. Add paged,
  revision-checked locator records to `dashdom_extract`.
- Run each Playwright page in a fresh worker. Add an [isolated MCP server](integrations/isolation/)
  with per-session processes and optional restricted Linux containers.
  Check [document content policies](docs/SPEC.md#document-content-policy)
  for scripts, inline handlers, connections, forms and base URLs.
- Fix the remaining 54 failures in the [pinned URL constructor suite](docs/results/compat-windows/urls-current.json).
  Parse inserted HTML in its element context so table updates keep their cells.
- Expand [local browser checks and the static site audit](docs/results/site-audit/).
  Prepare a [dedicated Linux benchmark](docs/DEDICATED_LINUX.md).

- Wait for network and DOM activity to settle, inspect structured errors,
  and read compact page summaries or Markdown.
- Crawl static pages on one origin with request limits, robots rules,
  deduplication and controlled concurrency. Opt into JavaScript discovery,
  structured previews and resumable queue files.
- Extend JavaScript URL handling and HTML element interfaces. Exercise
  React, Vue, Angular and Next.js in local client-side navigation tests.
- Add Python and Node.js clients, named tab profiles, a local HTTP reader
  and two CDP endpoints including a [Playwright bridge](integrations/cdp/PLAYWRIGHT.md).
  Allow the operator to persist selected Web Storage preferences.
- Test event ordering and recovery after a missing dynamic module in four
  apps. Support Next.js history changes with zero-offset scroll APIs.
- Add optional Linux process limits and enforce cookie prefix requirements.
  See the [source build guide](docs/DEVELOPMENT.md)
  for compatibility tests, measurements and remaining limits.

## [0.6.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.6.0) · 2026-12-28

### Lazy loading and single-page apps

- Load JavaScript with `import()` from an event handler, timer or script.
  Concurrent requests for a module share the download and namespace.
  Catch a failed import and continue using the current page.
- Use inline [import maps](docs/SPEC.md#javascript-modules) for named
  dependencies, path prefixes and scoped overrides.
- Start the full browser with `--allow-cross-origin-modules` to enable
  anonymous module requests to sites that allow the page origin via CORS.
  This is off by default. Imported code runs with page privileges.
- A [Preact 10.26.4 test](scripts/check_preact.py) renders and updates a
  small HTML app with static or dynamic imports. DashDOM now exposes text
  nodes, siblings, HTML namespace creation and attribute snapshots.
- Choose **Show stops** in the [train challenge](https://dattadhebe.github.io/dashdom/routes.html).
  The module downloads on the first request. The exercise works in English
  and Spanish. Reader continues to load public pages with scripts disabled.

## [0.5.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.5.0) · 2026-12-28

### Multi-select forms, single-page navigation and JavaScript modules

- The full server now has 18 MCP tools. Use `dashdom_select` or Rust
  `Browser::select` to replace a set of options or clear it. Listboxes
  expose selection counts and indices. Form submissions preserve repeated
  values in document order.
- Back and Forward restore routes within the current document, including
  JSON history state. Page scripts can use `pushState`, `replaceState`,
  fragment navigation, `popstate` and `hashchange`. Traversal to another
  document still loads it with GET.
- QuickJS runs inline and external modules with static same-origin imports,
  shared dependencies and `import.meta.url`. Dynamic imports and import
  maps remain unsupported. See the [compatibility notes](docs/SPEC.md#javascript-modules).
- Try all three features in the [train search](https://dattadhebe.github.io/dashdom/routes.html)
  or [in Spanish](https://dattadhebe.github.io/dashdom/routes.html?lang=es).
  Use the full browser for this task. Reader keeps JavaScript disabled.

## [0.4.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.4.0) · 2026-12-28

### Keyboard input and radio buttons

- The full server now has 17 tools. Use `dashdom_press` with a reference
  or role and name to send Enter, Space, Tab, Shift+Tab, Escape or an arrow
  key. Rust applications can call `Browser::press`.
- `dashdom_controls` reports the focused control and the checked state
  of native radios. Named radios belong to a single group within each form.
  Canceling a click restores the previous choice.
- Enter can submit a text field through the first submit button.
  Forms include external fields linked by `form` and omit disabled fields.
  Click and fill can now trigger focus handlers. Refresh the revision
  after each action.
- Reader remains read-only. Use the [full browser](https://dattadhebe.github.io/dashdom/agents.html)
  for the [keyboard exercise](https://dattadhebe.github.io/dashdom/booking.html).
  The [tool reference](docs/SPEC.md#keyboard-and-radio-controls) describes
  the supported keys and current limitations.

### Release checks

The installer workflow fetches the five native archives and checksum
manifest once. All five platform jobs verify those files again before
building packages. This cuts public release file requests from 30 to 6
per successful installer run, excluding retries.

## [0.3.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.3.0) · 2026-12-28

### Read articles and HTML tables

- `dashdom_article` returns ordered text blocks with source links.
  `dashdom_table` returns the caption, column labels and rows, including
  tables with merged headers. Both tools read the loaded tab. Pass its
  `revision` to detect changes between reads.
- Request up to 20 blocks or rows at a time and continue with `next_offset`.
  The CLI supports `--article` and `--table 0` on `dashdom navigate`.
  The full MCP server now offers 16 tools.
- DashDOM Reader 0.3.0 keeps its single `dashdom_read` tool. The new
  `format` argument accepts `article` and `table`. Existing calls default
  to `page`. Each call still loads a fresh page with JavaScript disabled.

### Try the upgrade

[Update the browser](https://dattadhebe.github.io/dashdom/install.html)
or refresh the Reader plugin in your client. Start a new agent session and
try the [morning ferry challenge](https://dattadhebe.github.io/dashdom/reading.html).
Ask for the last train that meets the transfer rule and the row that proves it.

## Reader plugin 0.2.1 · 2026-12-28

On Windows, the first read can encounter a temporary lock while caching
the browser. Reader now retries that file operation for up to 2.52 seconds.
It checks the executable before use and never repeats the page request
in response to a file lock. The browser remains at v0.2.0.

## [0.2.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.2.0) · 2026-12-28

### Find details on long pages

- Use `dashdom_text` on an open tab to search for a literal phrase or read
  past the first 4,000 characters. The tool returns the source URL, character
  offsets and revision. A changed document invalidates the continuation.
- Use `dashdom navigate URL --find "phrase" --limit 200` for a single
  passage or `--text --offset 4000` to start at a specific character.
  Rust callers can use `Browser::read_text`.
- The full server has 14 MCP tools. Snapshot, controls, changes, extraction
  and text inspection advertise read-only access to the loaded page.
  The original 13 tools keep their arguments and response shapes.
- DashDOM Reader supports `query`, `offset` and `limit` on its existing
  `dashdom_read` tool. Each call loads a fresh public page. Choose the
  full browser when a task must stay on one revision.

### Upgrade and verify

1. [Install v0.2.0](https://dattadhebe.github.io/dashdom/install.html) through
   the same channel you used previously. If you only use the automatic
   reader, update its plugin through your client instead.
2. Start a new agent session. Check for `dashdom_text` on the full server
   or `query` in the reader's `dashdom_read` input schema.
3. Try “Open https://example.com/ and quote the sentence containing
   ‘documentation’.” An agent can return just the relevant passage.

See the [search examples and limits](docs/SPEC.md#read-and-search-long-pages)
and the [changes since v0.1.0](https://github.com/DattaDhebe/dashdom/compare/v0.1.0...v0.2.0).

## [0.1.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.1.0)

The first public developer preview shipped standalone binaries for five
platforms, a JSON CLI, an embedded JavaScript engine and 13 MCP tools for
navigation, multilingual forms, waits, extraction and session management.
