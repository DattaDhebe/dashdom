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
- Added unit cases for local/private destinations, secret query redaction,
  multilingual extraction, bounded selectors, and stale references.
- Added [SPEC.md](SPEC.md), [ROADMAP.md](ROADMAP.md), and
  [BENCHMARKS.md](BENCHMARKS.md).

## Verification

- Repository status was clean except for the pre-existing untracked
  `DashDOM-Codex-Goal.md`, which was preserved.
- Rust validation has not run: `cargo`, `rustc`, and `rustup` were not found in
  the environment. The available WinGet source identifies `Rustlang.Rustup`,
  but installing a toolchain has not been authorized or performed.
- No integration test, independent MCP client, benchmark, cross-platform
  build, Clippy run, or package smoke test has run.

## Next actions

1. Install/use a stable Rust toolchain; run `cargo fmt --check`, `cargo test`,
   `cargo clippy --all-targets --all-features -- -D warnings`, and
   `cargo build --release`.
2. Resolve compiler and dependency feature/API issues before proceeding.
3. Add a local HTTP fixture integration test and independently launch MCP
   stdio to validate tool discovery/navigation/extraction.
4. Decide and document the JavaScript engine, mutable DOM, event-loop, and
   standards compatibility architecture before claiming dynamic-site support.
5. Resume from the first incomplete item in [ROADMAP.md](ROADMAP.md).

