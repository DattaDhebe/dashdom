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

- [x] Share HTTP(S), cookie, redirect, document and history state across the
  Rust library, CLI and stdio MCP server.
- [x] Support isolated tabs, live CSS inspection, stable controls and changes.
- [x] Embed QuickJS, connect DOM events, promises, timers, fetch and XHR, and
  support asynchronous form submission and readiness waits.
- [x] Exercise real stdio tools on generated multilingual pages and verify
  failures, cancellation, isolation and session cleanup.
- [x] Add language selection, legacy encoding support and scripts-off inspection.
- [ ] Expand compatibility for modern applications. Priorities include module
  scripts, history routing, keyboard input, more form controls and DOM conformance.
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

