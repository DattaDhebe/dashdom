# DashDOM roadmap

[PROGRESS.md](PROGRESS.md) records run evidence and outstanding verification.
An implemented preview feature can still have [compatibility limits](docs/SPEC.md).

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

- [x] Exercise Codex discovery and a multi-call form workflow in an isolated profile.
- [x] Add locked CI, standalone archive generation, license notices, checksums
  and tests against an unpacked executable.
- [x] Verify [native CI](PROGRESS.md#hosted-ci) on Windows x64 MSVC, Linux x64 GNU
  and macOS ARM64, including the extracted executables.
- [x] Prepare checksummed packages and keep them unpublished.
- [ ] Check more independent MCP clients, Windows on ARM and Linux ARM64.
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

