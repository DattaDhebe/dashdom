# Dashdom development progress

Updated: 2026-12-27

## Current status

Early static-browser prototype. The repository has an async HTTP fetch path,
bounded HTML inspection, and an official MCP stdio server in source. It is not
a complete browser and does not execute JavaScript.

## Implemented in this work

- Added the initial Rust library and CLI module structure.
- Added HTTP/HTTPS URL parsing, DNS destination checks, destination pinning,
  proxy disablement, manual checked redirects, request deadlines, and an 8 MiB
  cap.
- Added title/text snapshots, bounded CSS extraction, generation-scoped
  interactive references, link navigation, and MCP tools.
- MCP tools return structured content as well as a readable JSON text block.
- Added named, isolated MCP contexts (32 maximum), explicit close-session
  cleanup, separate in-memory cookie jars, and a 32-origin client limit per
  context.
- Added a 50-entry per-context navigation history with back/forward MCP tools
  and forward-history truncation after a new navigation.
- Added an async local-fixture navigation test that follows a link and verifies
  stale-reference rejection, plus tests for IPv6 special-use ranges.
- Added cookie-jar and MCP session isolation/capacity tests.
- Added unit cases for local/private destinations, secret query redaction,
  multilingual extraction, bounded selectors, and stale references.
- Added [SPEC.md](SPEC.md), [ROADMAP.md](ROADMAP.md), and
  [BENCHMARKS.md](BENCHMARKS.md).

## Verification

- Installed the official Rust 1.101.0 stable toolchain from its verified
  rustup-init download in the user profile.
- `cargo metadata --no-deps` passed and `cargo fmt --all -- --check` passed
  after formatting.
- `Cargo.lock` was generated and is included for repeatable dependency
  resolution.
- `cargo test --all-targets` resolved and downloaded dependencies, but stopped
  before compiling Dashdom because `link.exe` is missing. This environment has
  no Visual C++ Build Tools, Windows SDK, or alternate native linker.
- GitHub Actions for commit `543a70c` passed formatting and all tests on Linux,
  macOS, and Windows. Clippy failed on an unused import and an MCP router field;
  both were corrected in the current unverified session-isolation changes.
- GitHub Actions for `4c6cf8f` passed formatting but Linux tests found temporary
  lock-guard lifetime errors in the new session MCP methods. Those result
  expressions have been split into locals; this fix and the current history
  changes remain unverified. macOS/Windows job results are still pending.
- A full MCP client interoperability test, release build, Clippy rerun, and
  benchmark remain outstanding.
- Repository status includes the pre-existing untracked
  `DashDOM-Codex-Goal.md`; it was preserved and not staged.

## Next actions

1. Commit and push current history work; resolve CI compiler/test/Clippy
   feedback from the session change.
2. Independently launch MCP stdio to validate tool discovery/navigation/
   extraction, then add a protocol-level test.
3. Provide the Visual C++ Build Tools and Windows SDK or use CI for native
   Windows validation and release builds.
4. Decide and document the JavaScript engine, mutable DOM, event-loop, and
   standards compatibility architecture before claiming dynamic-site support.
5. Continue from the first incomplete item in [ROADMAP.md](ROADMAP.md).

