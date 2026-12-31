# DashDOM implementation plan through v2.0.0

DashDOM runs JavaScript for browser automation, crawling and AI agents.
It has no graphical renderer. Keep screenshots, pixel hit testing and
bundled AI models outside the engine. A developer should be able to run a
local browser without deploying a service or supplying an AI provider key.

[Current releases](../CHANGELOG.md) · [Progress and evidence](../PROGRESS.md) ·
[Contributor roadmap](../ROADMAP.md) · [Stable interfaces](STABILITY.md)

The [changelog](../CHANGELOG.md) tracks releases. The recommendations are
ordered within each version. Ship fixes as patches when ready, particularly
those affecting isolation. Document incomplete features with each release.

## v1.1.0 · Real websites

The [release checks](results/v1.1.0/) include five native packages.
The [100-site audit](results/web-reads/) found 16 clean matches and 32
partial matches. The broader workflow target remains open.

1. Freeze 100 public tasks before collection. Measure each scripted read
   against the original HTML from the same response. Keep denied requests,
   unavailable pages and errors in the denominator. Publish the categories
   and cases in an interactive dashboard.
2. Ship template, fragment and locator changes. Check hydration and keyed
   updates in React and Vue, split modules in Angular and route changes
   with dynamically loaded Next.js chunks. Verify content and history.
3. Add Shadow DOM traversal, slots, event propagation and focus tests.
   Exercise late mutations, readiness events, lazy data, named-control
   waits, form validation and submitter behavior.
4. Check at least 50 local workflows against browsers, retain all 987 URL
   constructor passes and preserve the CLI and MCP contracts. Expand the
   public sample with sites where a user action or a script is necessary.
   A read that already succeeds from static HTML is weak evidence for
   interactive application support.

## v1.2.0 · Playwright and CDP

Use v1.2.1 for this milestone. The [initial tag](https://github.com/DattaDhebe/dashdom/actions/runs/52601347819)
stopped at the same-URL submission check before a release was published.

The [original paired client tests](results/playwright/dashdom-cf23c3d.json) passed 115 of 117 operations
in both Python and Node.js. The [source measurements](results/engine-cf23c3d/)
include scripted actions, URL parsing and concurrent sessions.

1. Inventory non-rendering calls and freeze a versioned API matrix before
   implementation. Exercise each supported operation through Python and
   Node.js with the same assertions. Give unsupported operations explicit
   diagnostics and make the matrix searchable.
2. Implement locator chains, filtering, assertions and action readiness.
   Cover keyboard input and form actions with changing DOMs. Never repeat a
   dispatched gesture on a retry.
3. Bind same-origin frame navigation and frame locators to the correct
   document. Test popups, new pages and independent contexts along with
   ordered navigation, lifecycle, request and response events in CDP.
4. Run 100 or more automated regressions. Target 90% of the predefined
   API suite. Report unsupported calls and failed cases individually.

## v1.3.0 · Browser isolation

The [v1.3.0 release checks](results/v1.3.0/) cover packages and upgrades.
The [development checks](results/engine-20b7a85/) cover six native hosts,
disposable workflows and site assignments. See the [review scope](../integrations/isolation/REVIEW.md)
for the outstanding independent assessment.

1. Check the Linux x64 and ARM64 workers, Windows process limits and
   available macOS restrictions on native hosts. Report the guarantees
   available on each platform before accepting a request.
2. Add configurable per-site workers, disposable contexts, restricted
   filesystem access and session CPU and memory budgets. Terminate workers
   that exhaust their budgets and clear state before reuse.
3. Apply destination allowlists, CSP and origin checks to navigations,
   redirects and subrequests. Enforce agent permissions at the action
   boundary and record decisions in a redacted audit trail.
4. Arrange an independent security review, track findings and verify fixes.
   Distinguish platform test results from the independent assessment.

## v1.4.0 · Crawling and extraction

The [v1.4.0 release checks](results/v1.4.0/) cover packages, upgrades and the new crawler.
The [development measurements](results/engine-1638528/) include interrupted
exports, browser comparisons and native checks.
The [navigation update](results/playwright/) raised the paired score to 116/117.
The [source guide](CRAWLING.md) includes the options, schema limits
and recovery examples. The [reference test](../scripts/check_crawl_reference.py)
compares eight local pages and one robots denial with browser DOMs.
The [interruption test](../scripts/check_crawl_exports.py) checks all
three formats with full and changed-only output.

1. Discover sitemaps, sitemap indexes and pagination. Resolve canonical
   links within configured domain and depth boundaries. Respect robots
   rules, adapt pacing and deduplicate URLs conservatively.
2. Persist a recoverable frontier and prior content fingerprints for
   incremental crawls. Detect changed pages and duplicate content.
3. Extract structured JSON, JSON-LD and Schema.org data, articles, tables
   and Markdown. Validate against a declared schema. Stream CSV, JSONL and
   Markdown exports without repeating completed records after a restart.
4. Interrupt a multi-page crawl, resume it and compare the exported rows
   and requests with a clean run. Document the planned output options
   before exposing them in the stable CLI.

## v1.5.0 · Throughput and memory

The [release checks](results/v1.5.0/) measured five launches per platform.
All six runners met the startup, idle memory and binary size targets.
The Windows browser comparison below measures a different workload.

Source builds support [conditional static GETs](SPEC.md#conditional-static-navigation-source-build)
and [DNS rechecks](SPEC.md#dns-rechecks-source-build). The [JavaScript setup
experiment](results/quickjs-installer/) measured the built-in bindings in
fresh runtimes. Warm setup took about 24% less time in both series.
Cold results varied. Use the [static CLI test](../benchmarks/PARSER.md)
to check extraction, elapsed time and peak process memory together.
The [large-page trial](results/cli-5c0e7ed/) measured an 18.6% drop
in median peak working set on one optimized Windows fixture. The small
page used 0.5% more memory.

The [Python pool](../integrations/clients/READ_POOL.md) schedules independent
reads with a per-origin limit. The [batch scheduler](../integrations/clients/CRAWL_POOL.md)
limits parallel crawls by domain. The [short overlap trial](results/engine-991a76e/#concurrent-sessions-and-connections)
used four persistent MCP processes and a separate driver. It checks 100
simultaneous sessions on loopback. The [first day-long trial](results/engine-5c0e7ed/#endurance)
ended early at round 413. Both the 24-hour and 300-workflow targets
remain open. The [offline registration tool](../benchmarks/compat/ROSTER.md)
keeps the original 100 reads and reserves 200 places for scripted reads
and interactions. The [first-attempt collector](../benchmarks/compat/COLLECT_ROSTER.md)
supports all three cohorts, including one approved local-state button
per interaction. Missing cases receive no credit.

The [matched browser trial](results/engine-991a76e/#windows-timing-and-memory)
measured 172.2 ms and 7.1 MiB on shared Windows hardware. The Firefox
ratio reached the target in this run. The time, memory, Chrome and Edge
targets remain open. Verify the
[full endurance report](../benchmarks/compat/SOAK.md) independently.

1. Measure cold and warm execution separately. Profile JavaScript startup,
   DOM allocation and selectors, then evaluate streaming HTML parsing,
   connection reuse, cache validation and DNS expiration.
2. Schedule independent pages in a bounded worker pool with per-domain
   concurrency, idle cleanup and resource limits. Retire workers on memory
   pressure and verify session state cannot cross task boundaries.
3. Test 100 concurrent sessions, 300 representative workflows and 24
   continuous hours. Re-run matched Chrome, Edge and Firefox measurements.
   The proposed speed ratios are 15×, 18× and 20× respectively. Compute
   each ratio from timings on the same host and workload.

## v1.6.0 · JavaScript and web APIs

The [release checks](results/v1.6.0/) measured five launches per platform.
All six runners met the targets for startup, idle memory and executable size.
The Windows browser comparison measures a separate local workload.

The [local comparisons](results/web-api/) found agreement on 73 of 74
cases across four engines. The tests cover module resolution,
mutation observers, buffered responses, custom elements, Web Storage,
UTF-8, SPA history, in-memory IndexedDB and [locale identifiers](SPEC.md#locale-identifiers).
Chrome and Edge delivered
replacement callbacks in a different order on one custom element case.
The [17 pinned Encoding tests](results/web-api/#upstream-encoding-tests)
passed in all four engines. Framework coverage and additional web
standards work remain open. A [held-open stream](results/web-api/#server-sent-events)
checks incremental server-sent events. The [dedicated worker test](results/web-api/#dedicated-workers)
checks startup, message ordering and snapshot copies in both directions.
The [WebSocket test](results/web-api/#websocket-text-messages) verifies
two text messages and a clean close. Stream reconnection, binary
WebSocket messages and module workers remain open.

The [combined API trial](results/web-api/cost/#event-streams-workers-and-sockets)
measured a 201.5 KiB increase in executable size and no conclusive
change in ordinary page timings.
The [runtime evaluation](results/web-api/cost/#runtime-decision) keeps
the pinned QuickJS bindings. The [two-build comparison](results/web-api/cost/)
checks latency and memory separately and documents the slower rounds.

1. Extend module resolution, dynamic imports, import maps, custom element
   lifecycle callbacks, web components, MutationObserver and SPA history.
2. Extend Web Storage, IndexedDB, workers and internationalization. Cover
   Fetch, streams, WebSocket and server-sent events with bounded resources,
   cancellation and the same origin and permission policies.
3. Add pinned Web Platform Tests and rerun the application suite. Evaluate
   QuickJS upgrades using comparable compatibility, latency and memory data.

## v1.7.0 · Agent integrations

The [release checks](results/v1.7.0/) measured five launches per platform.
All six runners met the targets for startup, idle memory and executable size.
The Windows browser comparison measures a separate local workload.

Source builds include [project setup](CLIENTS.md#project-setup) and a
[native reader](SPEC.md#native-reader). The [SDK fixtures](../scripts/check_installed_sdk.py)
install local Python and Node packages without a package registry and test
both [one-page reads](../integrations/clients/#one-page-reads) and browser
sessions. [Matched trials](results/agent-sdk/) track cost on the existing
browser workload.
The [adapter tests](../integrations/frameworks/#verification) cover five
installed framework libraries. The Ollama and n8n examples have local
protocol tests. Live deployments remain unverified.
The [read plan helper](../integrations/workflows/) validates up to eight
static reads before dispatch. [Session helpers](../integrations/clients/#handling-changing-pages)
recover stale text reads and reject reused click IDs within a single client.
See the [upgrade checks](CLIENTS.md#verify-installed-python-and-node-sdks) for both clients.

1. Provide a single installation command with discovery, an explicit
   selection of clients and configurable permission profiles. Preserve
   each client's authorization and approval rules.
2. Offer semantic controls, compact snapshots and incremental updates.
   Bound reply size. Record and replay structured steps, recover stale
   references only for safe reads, prevent duplicate actions and return
   machine-readable diagnostics.
3. Publish tested Python and TypeScript SDKs and examples. Verify MCP
   configuration in Claude Code, Codex, Cursor, Gemini CLI and Windsurf.
   Exercise tools or readers for LangChain, LlamaIndex, CrewAI, AutoGen
   and n8n. Support local Ollama-based agents and custom REST clients.
   Report tested client versions separately from sample configurations.

## v1.8.0 · Developer tools

The [release checks](results/v1.8.0/) measured five launches per platform.
All six runners met the targets for startup, idle memory and executable size.
The Windows browser comparison measures a separate local workload.

The [Windows comparison](results/engine-113c270/) includes the inspector
fields in the executable. The timed workload left diagnostics off. Use
[benchmark history](history.html) to review individual studies.

The [source inspector](../integrations/devtools/) records a single SDK
tab. The [comparison page](history.html) and [compatibility report](compat-summary.md)
use archived measurements. CPU and memory samples cover the local child
on Linux and Windows. OTLP export writes a local file.

1. Keep the inspector optional. Connect its DOM explorer, mutation log,
   console and script diagnostics to the same session timeline as requests,
   resource usage and action history.
2. Show network waterfalls, CPU and memory profiles. Redact sensitive
   fields before emitting JSON traces and OpenTelemetry events.
3. Add local inspection, trace replay, dashboard, benchmark and diagnostic
   commands. Generate compatibility reports, benchmark history and animated
   architecture and release views from recorded data.

## v1.9.0 · Production readiness

The [release checks](results/v1.9.0/) measured five launches per platform.
All six runners met the targets for startup, idle memory and executable size.
The Windows browser comparison measures a separate local workload.

The [short session test](results/engine-8fd8e8d/) verified ten rounds
of 100 concurrent sessions. It also reports local task latency and
sampled memory separately. The [rebuild comparison](results/rebuilds/v1.5.0/)
records differences on both Windows architectures before the linker change.

The [migration guide](MIGRATION.md) covers staged upgrades, shutdown
and rollback. The [inventory and provenance checks](DEVELOPMENT.md#source-inventory-and-signed-provenance)
cover locked Rust sources and the primary build. Signing still needs a
tagged run. The seven-day trial and independent workflow review remain open.

1. Verify crash recovery, cancellation, graceful shutdown, persistent
   crawls, quota enforcement and startup configuration validation.
2. Maintain dependencies, verify reproducible builds and issue signed
   artifacts with a software bill of materials. Exercise installation and
   upgrade paths on every supported target. Supply migration guides,
   multilingual documentation and deployment examples.
3. Run 100+ concurrent sessions, a continuous seven-day test and 1,000
   representative website workflows. Seek independent compatibility
   verification. Require all stable contract tests to pass and resolve
   known critical release blockers before tagging.

## v2.1.1 · Scripted content and Markdown

The [Windows release](results/v2.1.1/) passed all 64 [MCP read checks](results/mcp-reads/v2.1.1.json).
Blocking classic scripts can write complete HTML fragments. Markdown now
includes the live departure time and platform on the train page.
The eight URLs cover a narrower task than the [public website study](results/web-reads/).

## v2.1.0 · Script limits and module recovery

The crawler supports [1–256 scripts per page](CRAWLING.md#script-count-per-page).
The default is 64. With partial reads enabled, an ordinary module error
can leave usable text even after top-level `await`. Check the error counters
before accepting it. See the [migration notes](MIGRATION.md#upgrade-to-210)
and [release checks](results/v2.1.0/). The three-site comparison tests a
specific failure mode and contributes no new public workflow scores.

## v2.0.2 · Concurrent JavaScript startup

The [candidate and release builds](results/rebuilds/v2.0.2/) produced
identical executables on all six targets. Median launch time through
MCP tool discovery ranged from 3.47 to 11.90 ms across the [hosted runners](results/v2.0.2/).
The [Windows test](results/v2.0.2/#ten-concurrent-javascript-opens) starts
ten sessions together and checks each session's state after opening,
revisiting, closing and reopening a page. It uses one fresh process per
version in each pair.

## v2.0.1 · Partial reads

The [release checks](results/v2.0.1/) measured five launches per runner.
All six runners met the targets for startup, idle memory and executable size.
The [public read study](results/web-reads/#v201-recovery) found 16 clean
and 48 partial matches. All 64 phrases were already in the initial HTML.
The [local comparison](results/recovery/) covers startup listeners and
module or classic script failures. The website target remains open.

## v2.0.0 · Production-scale infrastructure

The [release checks](results/v2.0.0/) measured five launches per platform.
All six runners met the targets for startup, idle memory and executable size.
The Windows browser comparison measures a separate local workload.

The [repeated 100-site study](results/web-reads/#v20-preview) recorded
18 clean and 33 partial reads. A 2,000-workflow study is still needed.

The [Windows comparison](results/engine-4275478/) includes the
[v1.0.0 client replay](STABILITY.md#replay-the-v100-clients) and the
separate 1,000-session trial. Neither measures website coverage.

The v2.0.0 source includes an [embedded reader](RUST.md),
[Go](../integrations/go/) and [Java](../integrations/java/) integrations
and a [static read coordinator](../integrations/cluster/). Its in-memory
queue admits named resources and tracks bounded usage by workspace.
An optional [local journal](../integrations/cluster/#recover-a-stopped-queue)
restores pending work after the previous workers stop.
The [Linux Docker check](results/worker-85e66ea/) exercised one network-disabled
worker. The [Kubernetes example](../integrations/cluster/deploy/) has offline checks.
Two [native session checks](results/static-sessions/) reached 500
simultaneous static tabs on one Windows host. A separate
[human approval checkpoint](../integrations/workflows/APPROVALS.md)
checks a button's identity and revision before dispatch.
Live multi-host deployment, automatic failover and interactive session
handoff remain open.

1. Separate the Rust engine, session manager and scheduler behind stable
   extension interfaces. Keep independent contexts and optimized DOM and
   JavaScript execution available locally. Expand standards coverage.
2. Add optional remote execution with distributed queues, load balancing
   and horizontal worker scaling. Demonstrate self-hosted containers and
   Kubernetes deployments with explicit isolation and resource policies.
3. Share semantic page state, incremental context, extraction schemas and
   reusable workflows through one agent interface. Coordinate multi-agent
   sessions with human approval checkpoints for sensitive actions.
4. Enforce workspace separation, role-based access, retention settings and
   organization resource policies. Provide audit and usage reports.
5. Stabilize the Rust API, publish Python, JavaScript and TypeScript SDKs,
   provide Go and Java clients and document plugins and marketplace
   packaging. Publish the compatibility dashboard with its test definitions.

```mermaid
flowchart TD
    Clients[AI agents, developers and crawlers] --> Entry[CLI, MCP, CDP and REST]
    Entry --> Sessions[Session manager]
    Sessions --> Queue[Task scheduler]
    Queue --> Workers[Isolated workers]
    Workers --> Engine[DashDOM Rust engine]
    Engine --> DOM[HTML and DOM]
    Engine --> JS[JavaScript runtime]
    Engine --> Net[Networking]
    Engine --> Store[Storage]
    DOM & JS & Net & Store --> Extract[Structured extraction]
    Extract --> Output[JSON, Markdown and agent context]
    Sessions --> Diagnostics[Monitoring and diagnostics]
    Workers --> Policy[Permissions and resource limits]
```

## Proposed milestones

Only the v1.0.0 [local benchmark](BENCHMARKS.md) column contains
measurements. Session counts are load-test sizes. The website percentages
require representative workflows and cannot be inferred from API tests,
static replay or local examples.

| Measure | v1.0.0 | v1.1.0 | v1.5.0 | v1.9.0 | v2.0.0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Median for 20 tasks | 81.1 ms | ≤75 ms | ≤60 ms | ≤55 ms | ≤50 ms |
| Sampled private memory | 7.2 MiB | ≤7 MiB | ≤6 MiB | ≤6 MiB | ≤5 MiB |
| Representative workflows | Unverified | 100 | 300 | 1,000 | 2,000 |
| Website success | Unverified | ≥90% | ≥90% | ≥90% | ≥95% |
| Concurrent sessions | Unverified | 10 | 100 | 100+ | 500+ |
| Agent integration targets | — | 5 | 8 | 14 | 15+ |

## Release checks

1. Implement the planned changes with regression and reference browser tests.
2. Verify isolation, quotas, performance, memory and all Linux, Windows
   and macOS builds. Archive raw measurements and identify the tested commit.
3. Refresh architecture diagrams, generated benchmark animations, the
   README and the profile using verified figures. Record limitations.
4. Publish the changelog, release and supported packages. Check clean
   installation and upgrades from the previous version.
