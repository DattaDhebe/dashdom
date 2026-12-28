# DashDOM roadmap

[PROGRESS.md](PROGRESS.md) records run evidence and outstanding verification.
An implemented preview feature can still have [compatibility limits](docs/SPEC.md).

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
- [ ] Compare a pinned set of upstream Web Platform Tests with a reference
  browser and report missing APIs, skipped cases and regressions.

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
- [ ] Compare event order, lazy module failures and rendering on additional
  independent SPA fixtures, including React and Vue.
- [ ] Let clients diagnose a failed step from a bounded, redacted description
  of navigation, script and network errors.
- [x] Share HTTP(S), cookie, redirect, document and history state across the
  Rust library, CLI and stdio MCP server.
- [x] Support isolated tabs, live CSS inspection, stable controls and changes.
- [x] Embed QuickJS, connect DOM events, promises, timers, fetch and XHR, and
  support asynchronous form submission and readiness waits.
- [x] Exercise real stdio tools on generated multilingual pages and verify
  failures, cancellation, isolation and session cleanup.
- [x] Add language selection, legacy encoding support and scripts-off inspection.
- [ ] Harden isolation for high-risk pages with process-level resource limits,
  more complete cookie and content policies, and a documented security response process.

## Clients and distribution

- [x] Expose a provider-independent [stdio server, CLI and Rust library](docs/CLIENTS.md).
- [x] Exercise the official TypeScript MCP SDK and the independent Rust client.
- [x] Exercise Codex discovery and a multi-call form workflow in an isolated profile.
- [x] Add locked CI, standalone archive generation, license notices, checksums
  and tests against an unpacked executable.
- [x] Verify [native CI](PROGRESS.md#distribution) on Windows x64 MSVC,
  Linux x64 and ARM64 GNU, Intel Mac and Apple silicon, including the
  extracted executables.
- [x] Prepare checksummed packages with embedded license notices.
- [ ] Verify more end-user hosts with real workflows and document their versions.
- [ ] Check Windows on ARM.
- [ ] Measure child process CPU time and peak memory on macOS.

## Measurements

- [x] Freeze 20 tasks in five groups and implement raw logging, independent
  checking, two paired trials, bootstrap analysis and per-group p95 gates.
- [x] Run a native Windows DashDOM-only correctness smoke suite.
- [x] Run the paired smoke against the pinned Lightpanda binary on Linux.
- [x] Profile, optimize, measure both full trials and repeat on the packaged build.
- [x] Verify correctness, confidence and group latency gates on the Linux VM.
  See [the benchmark guide](docs/BENCHMARKS.md).
- [ ] Replicate on dedicated Linux hardware and expand workload coverage.

