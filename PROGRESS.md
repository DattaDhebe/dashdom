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
- Added an async local-fixture navigation test that follows a link and verifies
  stale-reference rejection, plus tests for IPv6 special-use ranges.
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
- Repository status includes the pre-existing untracked
  `DashDOM-Codex-Goal.md`; it was preserved and not staged.
- No integration test, independent MCP client, benchmark, cross-platform
  build, Clippy run, or package smoke test has run. The GitHub CI matrix is
  configured to cover Windows, Linux, and macOS once pushed.

## Next actions

1. Provide the Visual C++ Build Tools and Windows SDK or use a Linux/macOS
   runner; rerun `cargo test --all-targets`, Clippy, and release build.
2. Resolve any compiler and dependency feature/API issues reported by native
   builds before proceeding.
3. Add a local HTTP fixture integration test and independently launch MCP
   stdio to validate tool discovery/navigation/extraction.
4. Decide and document the JavaScript engine, mutable DOM, event-loop, and
   standards compatibility architecture before claiming dynamic-site support.
5. Resume from the first incomplete item in [ROADMAP.md](ROADMAP.md).

