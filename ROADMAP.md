# Dashdom roadmap

This roadmap is ordered by prerequisites. Items are not marked complete until
implemented and verified.

## Milestone 0: baseline and honest scope

- [x] Inspect the existing repository and preserve the untracked Codex goal
  attachment.
- [x] Document current scope, limitations, security model, and next milestones.
- [ ] Establish a reproducible build and test environment; Rust toolchain is
  not currently available in the execution environment.

## Milestone 1: static navigation and MCP

- [x] Add an async HTTP/HTTPS fetcher with redirect validation, DNS pinning,
  timeouts, and response size limits.
- [x] Add HTML snapshots, CSS text extraction, and generation-scoped link refs.
- [x] Add official Rust MCP SDK stdio tools.
- [x] Add named per-process MCP contexts with separate cookie jars and a
  configurable fixed session/origin-client cap.
- [ ] Compile, run tests, and exercise a real MCP client.
- [ ] Add navigation integration tests with a safe local fixture server.

## Milestone 2: browser state and interactions

- [x] Add per-session cookies, bounded navigation history, and explicit
  session cleanup. Cookie count and aggregate bytes are not yet capped.
- [ ] Add cancellation propagation and safe cleanup for in-flight work.
- [ ] Add meaningful form submission, keyboard, and DOM event behavior only
  after selecting a standards-compatible DOM/runtime architecture.
- [ ] Add an independent JavaScript engine and browser-compatible task queue;
  prove promises, timers, fetch, XHR, and client-side routing with tests.
- [ ] Add stale-reference, asynchronous form, session-isolation, malformed
  document, and multilingual end-to-end coverage.

## Milestone 3: MCP product

- [ ] Add incremental change tracking and token-aware structured outputs.
- [ ] Add session management and parallel browsing with per-context limits.
- [ ] Consider Streamable HTTP only with explicit authentication, origin checks,
  and deployment documentation.
- [ ] Verify Codex, Claude Code, Cursor, and an independent MCP client.

## Milestone 4: reliability and distribution

- [ ] Add cross-platform CI, Clippy, locked builds, integration tests, and
  dependency/license checks.
- [ ] Package and smoke-test standalone binaries and installers on Windows,
  Linux, and macOS.
- [ ] Add Rust SDK docs, architecture diagrams, troubleshooting, and releases.
- [ ] Publish a threat model and security response process.

## Milestone 5: measured performance

- [ ] Pin a stable Lightpanda release and establish comparable task baselines.
- [ ] Implement the frozen 20-task paired benchmark plan in
  [BENCHMARKS.md](BENCHMARKS.md).
- [ ] Profile real workloads before changing performance-sensitive code.
- [ ] Claim a speed advantage only if every correctness and statistical
  acceptance condition is met and independently reproducible.

