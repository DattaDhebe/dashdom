# DashDOM roadmap

[PROGRESS.md](PROGRESS.md) records run evidence and outstanding verification.
The [1.x and 2.x stability policy](docs/STABILITY.md) defines the core interface.
See the [browser reference](docs/SPEC.md) for web API coverage.

## From v1.1.0 to v2.0.0

The recommended order starts with real sites, then automation compatibility,
then isolation. The [version plans](docs/VERSIONS.md) list implementation
steps, tests and proposed targets for every release. Compare the
[v1.0.0 baseline](docs/results/v1.0.0/) and [v1.1.0 development checks](docs/results/engine-5fd2016/).

| Version | Implementation priority | How to check it |
| --- | --- | --- |
| **v1.1.0** | Make page reads, hydration and actions reliable | [100 public reads](benchmarks/compat/#public-reads-with-javascript), 57 local workflows, 987 URL cases |
| **v1.2.0** | Expand Playwright and CDP | [v1.2.1 shipped](docs/results/v1.2.1/). [115/117 paired checks](docs/results/playwright/dashdom-cf23c3d.json) on a development build. The [new bridge](docs/results/playwright/) passes 116/117. The protected attribute restriction remains. |
| **v1.3.0** | Confine untrusted work per site | [v1.3.0 shipped](docs/results/v1.3.0/). [Platform restrictions](integrations/isolation/) vary. [Independent review](integrations/isolation/REVIEW.md) is pending. |
| **v1.4.0** | Crawl and extract structured data | [Release checks](docs/results/v1.4.0/). [All six interrupted exports](docs/results/engine-1638528/#recovering-a-crawl) matched a clean run. [Crawl guide](docs/CRAWLING.md) |
| **v1.5.0** | Reduce memory and scale concurrent work | [Release checks](docs/results/v1.5.0/), [parallel reads](integrations/clients/READ_POOL.md), [per-domain crawling](integrations/clients/CRAWL_POOL.md) and [100 simultaneous sessions](docs/results/engine-991a76e/). The [first endurance attempt](docs/results/engine-5c0e7ed/#endurance) stopped early. The [300-workflow study](benchmarks/compat/ROSTER.md) is pending. |
| **v1.6.0** | Expand JavaScript and web APIs | [Release checks](docs/results/v1.6.0/) · [73/74 local cases agreed across four engines](docs/results/web-api/). One custom element callback order differs. Framework coverage remains open. |
| **v1.7.0** | Integrate agents and SDKs | [Release checks](docs/results/v1.7.0/) · [Project setup](docs/CLIENTS.md#project-setup), [framework adapters](integrations/frameworks/), [static read workflows](integrations/workflows/) and [browser measurements](docs/results/engine-9831804/) |
| **v1.8.0** | Make failures and timings inspectable | [Release checks](docs/results/v1.8.0/) · [Offline inspector](integrations/devtools/), [benchmark history](docs/history.html) and [compatibility reports](docs/compat-summary.md) |
| **v1.9.0** | Improve release readiness | [Release checks](docs/results/v1.9.0/) · [Migration](docs/MIGRATION.md), [rebuild checks](docs/DEVELOPMENT.md#compare-native-builds) and [100 concurrent sessions](docs/results/engine-8fd8e8d/). The seven-day trial and 1,000-workflow study remain open. |
| **v2.0.0** | Coordinate static readers | [Release checks](docs/results/v2.0.0/) · [500 simultaneous static sessions](docs/results/static-sessions/) on one host. Multi-host deployment and 2,000 website tasks remain open. |

The [v2.0.1 patch](docs/results/v2.0.1/) expands opt-in
[partial reads](docs/CRAWLING.md#partial-reads). The [100-page audit](docs/results/web-reads/#v201-recovery)
and [local recovery checks](docs/results/recovery/) measure different tasks.

The [v2.0.2 patch](docs/results/v2.0.2/) focuses on simultaneous JavaScript
startup and skips a redundant crawl snapshot. The [ten-session comparison](docs/results/v2.0.2/#ten-concurrent-javascript-opens)
measures the first opens in fresh processes. The [browser comparison](docs/results/release-windows/)
uses warm sessions.

The [v2.1.0 release](docs/results/v2.1.0/) adds a script budget per page
and extends opt-in recovery to module evaluation errors. The
[paired study](docs/results/v2.1.0/#three-public-pages) revisits three of
the original sites. It leaves the compatibility target open.

## Version 1.0.0 and next steps

The [development guide](docs/DEVELOPMENT.md) describes how to run each check.
The [changelog](CHANGELOG.md) lists releases. Optional Playwright and
isolated worker launchers ship in the matching source archive.

| Area | Available in 1.0.0 | Remaining work |
| --- | --- | --- |
| Web apps | Quiet waits, event phases, lazy import recovery, live child replacement and [987/987 URL cases](docs/results/v1.0.0/urls.json) | More framework routing, chunk loaders and URL setter cases |
| Crawling and data | [JavaScript crawling, queue checkpoints and structured results](docs/CRAWLING.md), Markdown and named client tabs | Longer jobs and recovery from worker failures |
| Clients | Python, Node.js, loopback HTTP, [native Playwright locator subset](integrations/cdp/PLAYWRIGHT.md), [isolated workers](integrations/isolation/) and [selected Web Storage](docs/PROFILES.md) | Additional locator actions, assertions and browser events |
| Worker isolation | Verified Windows job quotas, Linux x64 restrictions and Docker policy checks before requests | The source launcher adds Linux ARM64 and [one worker per read](integrations/isolation/#isolated-reads-on-linux). Per-site isolation and independent review remain open. |
| Quality | [100-site static comparison](docs/results/v1.0.0/#public-static-extraction), [script-on and script-off controls](benchmarks/compat/), [release criteria](docs/DEVELOPMENT.md#release-criteria) and process measurements | Extend the [three local interactions](docs/results/interactions/) to representative scripted sites for the 90% target |

## Multilingual agent workflows

Help an agent find the right control on a changing multilingual page and
complete the task with smaller MCP replies. See the [acceptance plan](GOAL.md)
and [research behind it](docs/GOAL_RESEARCH.md).

- [x] Resolve native controls by name, reject stale or ambiguous actions
  and page through results past the snapshot limit.
- [x] Verify 48 multilingual workflows on Windows and reduce measured MCP
  reply bytes by at least half in both [matched trials](docs/BENCHMARKS.md#compact-mcp-replies-on-windows).
- [x] Verify the new controls and replies on hosted Linux, Windows MSVC
  and macOS runners.
- [x] Compare [pinned URL constructor tests](benchmarks/compat/#url-constructor-tests)
  from Web Platform Tests with Chrome, Edge and Firefox. Record mismatches and skips.

## Foundation and interaction

- [x] Read beyond the snapshot and find a phrase in a live tab with
  Unicode offsets and revision checks. [Source build guide](docs/SPEC.md#read-and-search-long-pages)
- [x] Give agents [structured articles and tables](docs/SPEC.md#read-articles-and-tables)
  with headings, column names, source links and explicit truncation indicators.
- [x] Support [keyboard-driven forms and radio groups](docs/SPEC.md#keyboard-and-radio-controls).
  Verify event order, focus changes and exactly one submission.
- [x] Support [multi-select fields](docs/SPEC.md#multi-select-controls),
  listbox discovery and repeated form values.
- [x] Restore [single-page routes](docs/SPEC.md#single-page-navigation)
  and JSON history state in the live document.
- [x] Run [JavaScript modules](docs/SPEC.md#javascript-modules) with shared
  same-origin static imports. Exercise all three features in a
  [bilingual route search](docs/routes.html).
- [x] Compare train searches and history with Chrome, Edge and Firefox
  using the [route exercise](docs/CLIENTS.md#repeat-the-route-checks-locally).
- [x] Support [dynamic imports and inline import maps](docs/SPEC.md#javascript-modules).
  Add opt-in anonymous cross-origin module requests with CORS checks.
- [x] Verify a Preact 10.26.4 app with static and lazy loading, keyed updates,
  user actions and Back and Forward [in a single tab](scripts/check_preact.py).
- [x] Run [React and Vue](scripts/check_frameworks.py) through list updates
  and history traversal. Check a client-side navigation in compiled
  [Angular and Next.js](tests/spa/) apps.
- [x] Compare event order and recovery after a failed page-level dynamic
  import on all four apps with independent browsers. [How to run](tests/spa/)
- [x] Let clients diagnose a failed step from a bounded, redacted description
  of navigation, script and network errors.
- [x] Share HTTP(S), cookie, redirect, document and history state across the
  Rust library, CLI and stdio MCP server.
- [x] Support isolated tabs, live CSS inspection, stable controls and changes.
- [x] Embed QuickJS, connect DOM events, promises, timers, fetch and XHR, and
  support asynchronous form submission and readiness waits.
- [x] Exercise real stdio tools on generated multilingual pages and verify
  failures, cancellation, isolation and session cleanup.
- [x] Add language selection, legacy encoding support and scripts-off inspection.
- [x] Add [Linux process limits](integrations/limits/), cookie prefix checks
  and a [private reporting and response process](SECURITY.md).
- [x] Apply [document restrictions](docs/SPEC.md#document-content-policy) to scripts,
  connections, forms and base URLs. Offer a worker per Playwright page or MCP session.
- [x] Offer Linux x64 and ARM64 workers with Landlock, seccomp and resource limits.
  Document the [architecture](docs/ARCHITECTURE.md) and worker lifetimes.
- [x] Apply Windows Job Object resource limits before a worker receives MCP requests.
- [x] Connect Playwright traversal and reload to the native history journal.
- [x] Exercise ARIA assertions, scoped locators and live select properties.
- [x] Support focus, blur, selection, caret edits, keyboard entry and
  [bounded selector expressions](integrations/cdp/SELECTORS.md) in Playwright.
- [ ] Expand CSP support and OS isolation. Track the remaining [deployment limits](SECURITY.md).

## Clients and distribution

- [x] Expose a provider-independent [stdio server, CLI and Rust library](docs/CLIENTS.md).
- [x] Exercise the official TypeScript MCP SDK and the independent Rust client.
- [x] Exercise Codex discovery and a multi-call form workflow in an isolated profile.
- [x] Add locked CI, standalone archive generation, license notices, checksums
  and tests against an unpacked executable.
- [x] Verify [native CI](PROGRESS.md#version-070) on Windows x64 MSVC,
  Linux x64 and ARM64 GNU, Intel Mac and Apple silicon, including the
  extracted executables.
- [x] Prepare checksummed packages with embedded license notices.
- [x] Verify [MCP Inspector](integrations/hosts/) and [Playwright](integrations/cdp/PLAYWRIGHT.md)
  with real workflows and document the tested versions.
- [x] Build and exercise Windows on ARM in [native CI](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379).
  The release archives still cover five platforms.
- [x] Measure child process CPU time and peak memory for an MCP launch on
  [Linux and macOS on x64 and ARM64](docs/results/v0.7.0/hosted.json).

## Measurements

- [x] Freeze 20 tasks in five groups and implement raw logging, independent
  checking, two paired trials, bootstrap analysis and per-group p95 gates.
- [x] Run a native Windows DashDOM-only correctness smoke suite.
- [x] Run the paired smoke against the pinned Lightpanda binary on Linux.
- [x] Profile, optimize, measure both full trials and repeat on the packaged build.
- [x] Verify correctness, confidence and group latency gates on the Linux VM.
  See [the benchmark guide](docs/BENCHMARKS.md).
- [x] Prepare and test the [dedicated Linux launcher](docs/DEDICATED_LINUX.md) offline.
- [ ] Run the paired workload on dedicated Linux hardware.
- [ ] Demonstrate 90% success on a representative, predeclared website and workflow sample.
  In the [static audit](docs/results/site-audit/) only 73 of 100 sources were available.

