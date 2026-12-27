# DashDOM progress

Updated 2026-12-28. This development preview builds on `0ed1efa` and
preserves the original MIT license. The local goal document and generated
packages are excluded from the implementation commit.

## Functionality

- The previous static prototype passed its 18 baseline tests on native Windows
  after resolving the missing MSVC linker locally. The new Rust engine shares
  a live HTML tree, CSS queries, HTTP(S), cookies, history, per-origin storage,
  script workers and actions across the library, CLI and stdio MCP server.
- The independent [Rust client](tests/mcp_stdio.rs) starts the binary,
  negotiates MCP 2025-11-25, inspects tool schemas, calls tools and checks
  EOF shutdown. Three catalogs in Japanese and Marathi produce winners 10,
  33 and 8. The fixture varies response order, changes availability at the
  same seed, counts submissions, checks all candidates, follows the winning
  link and rejects the stale button.
- Tests also cover Arabic right-to-left content, international form values,
  encoding and media types, script deadlines, heap limits, credentials,
  cookies, storage, redirects, origin policy, cancellation and session closure.
  The workload runner negotiates MCP 2025-06-18.
- Form handling now supports common inline event attributes, string
  `FormData`, repeated fields and `URLSearchParams`. Script-free forms
  still work. An unsupported background navigation raises an explicit error.
  External scripts share a navigation deadline. New regression tests cover
  endless promise chains, storage replacement at the quota, and JavaScript
  prototype isolation.
- An additional concurrency test releases a pending fetch whose callback
  loops indefinitely. In another tab it requires an input event and its DOM
  update to complete before the busy tab returns the script timeout.
- Codex CLI 0.177.4 discovered all 12 tools on the extracted Windows and
  Linux releases and completed a local form workflow through its app server
  in temporary profiles. The user's regular Codex configuration is unchanged.
  No model turn was needed.
- Public HTTPS smoke checks initially exposed missing DOM APIs. After adding
  language preferences, adjacent HTML insertion, element reordering, class
  lists, cookies, data attributes, image elements and inline styles, the
  release extracted a French paragraph on Example Domain and the Wikipedia
  portal title with scripts enabled. These are limited checks on changing
  live pages. No claim is made about other interactions on those sites.
- See [the specification](docs/SPEC.md) for supported behavior, quotas and
  limitations. No full-browser or production security claim is made.

## Local build and verification

Native Windows 11 x86_64, Rust 1.101.0 GNU, Zig 0.14.1 as the C compiler,
Rust LLD linker. MSVC `link.exe` was absent. The initial GNU link using
the bundled GNU linker and LLVM import libraries failed at process startup.
Relinking with Rust LLD resolved that failure. No WSL was used. The default
Rust toolchain was left unchanged.

| Final local check | Outcome |
| --- | --- |
| Formatting and locked Clippy with warnings denied | Passed |
| Locked tests | 30 library, 1 CLI and 9 independent MCP tests passed |
| Rust documentation | 1 compile test passed |
| Release and installation | Built on Windows GNU. All [9 MCP tests](docs/results/windows-gnu-current/standalone.txt) passed again after extraction with the child search path removed |
| Codex app server | [Temporary registration, discovery, form, extraction, request log and cleanup](docs/results/windows-gnu-current/codex.txt) passed on the packaged binary |
| Harness | 9 tests and the release 20-task smoke passed |
| Workflow syntax | Both workflow files passed actionlint 1.7.12 |

Both archives are unpublished. Each has a matching `.sha256` sidecar and
includes the executable, MIT license, third-party notices and an offline
[installation guide](docs/INSTALL.md).

| File under `target/dist` | Verified SHA-256 |
| --- | --- |
| `dashdom-0.1.0-x86_64-pc-windows-gnu.zip` | `077d3e955b75dc0bce0101de87c642916eb47a0e8f82e4f001dc1ecf2e52fe84` |
| `dashdom-0.1.0-x86_64-unknown-linux-musl.tar.gz` | `601340721327206cd00ba7cb873a89bb2f496d524505ec7c96885a386b30ed09` |

The Windows ZIP was repackaged to check the pinned Codex client during
packaging. Its executable matches the [Windows smoke](docs/results/windows-gnu-current/raw.jsonl)
byte for byte. Its PE imports showed system libraries only. An
independent clean Windows machine and the MSVC release remain unverified.

A hardware-accelerated Debian Linux VM ran the cross-compiled static musl
release after checking the checksum and extracting the tarball. All
[30 library tests](docs/results/linux-whpx/testlib.txt), the
[CLI test](docs/results/linux-whpx/testbin.txt), the
[8 original MCP tests](docs/results/linux-whpx/proof.txt) and the
[9 harness tests](docs/results/linux-whpx/test.txt) passed as UID 1000.
The guest used loopback only. The Linux build ran without installed browser
or Rust dependencies. The VM had a Python interpreter for measurements.

A separate fresh VM checked the archive checksum, extracted the
[same executable](docs/results/linux-whpx/binary.txt) and passed all
[9 standalone MCP tests](docs/results/linux-whpx/standalone.txt) with
no Python, Lightpanda or glibc loader installed. The second stage loaded
Python for the [Codex probe](scripts/check_codex.py) and ran the Linux
Codex CLI against the same binary. The [client log](docs/results/linux-whpx/codex.txt)
refers to registration inside a disposable `CODEX_HOME`. No account,
model call or external network access was used in the guest.

The local build tools live under ignored `target/tooling`. In this working
tree, run the following in PowerShell to resume the native verification.
On a normal Windows MSVC installation with the SDK, omit the first five lines.

```powershell
. .\target\tooling\fallback\env.ps1
$env:Path = "$PWD\target\tooling;$env:Path"
$env:CC_x86_64_pc_windows_gnu = "$PWD\target\tooling\cc.exe"
$env:AR_x86_64_pc_windows_gnu = "$PWD\target\tooling\ar.exe"
$env:RUSTFLAGS = "-Clinker=rust-lld -Clinker-flavor=ld.lld -Clink-self-contained=yes"
cargo fmt --all -- --check
cargo clippy --locked --all-targets --all-features -- -D warnings
cargo test --locked --all-targets
cargo test --locked --doc
cargo build --locked --release
.\scripts\package.ps1 -SkipBuild
target\tooling\python\python.exe -B scripts/check_codex.py target/release/dashdom.exe
target\tooling\python\python.exe -B benchmarks/test_bench.py -v
target\tooling\python\python.exe -B benchmarks/run.py smoke --dashdom target/release/dashdom.exe --out target/next-smoke
```

Use a fresh smoke output directory. Python is for the developer probes only.
A normal development host can use `python` in place of the local interpreter.

## Performance

The packaged Windows executable completed the 20-task smoke with a
1.90 ms median, 7.62 ms p95, 323.37 tasks per timed second and 12,928 KiB
peak working set. All 20 answers and actions were correct.

A local Windows profile comparing two DashDOM builds led to caching the
built-in JavaScript installer bytecode and fixed CSS selectors. The profile
had 800 measured tasks per build. Dynamic task median fell from 3.64 ms
to 2.51 ms and form median from 6.81 ms to 6.02 ms. These exploratory
measurements are separate from the Linux comparison.

Both complete comparisons passed on Linux against Lightpanda 1.0.11. The
[earlier report](docs/results/linux-whpx/first/report.json) and the
[packaged build report](docs/results/linux-whpx/packaged/report.json)
each cover two trials of 40 balanced paired blocks. On the packaged build,
median block ratios were 0.3597 and 0.3965. The 95% upper bounds were
0.3897 and 0.4123. Every action, answer, warm-up, parallel check, shutdown
and group p95 check passed. The result applies to the frozen workload on
this Linux VM. See [the benchmark guide](docs/BENCHMARKS.md) for limitations,
commands and the original data. Recompute from this checkout with

```powershell
target\tooling\python\python.exe -B scripts/verify_results.py --dist target/dist
```

The following local commands repeat the packaged comparison using the
existing offline guest tools. Use a new output name for each run. For
another machine, follow the native Linux instructions in the guide.

```powershell
.\target\tooling\linuxbuild\build.ps1
.\target\tooling\linuxbuild\package.ps1
Push-Location target/tooling/linuxvm
..\python\python.exe make.py ../guestapps/guest.tgz ../../dist/dashdom-0.1.0-x86_64-unknown-linux-musl.tar.gz ../../dist/dashdom-0.1.0-x86_64-unknown-linux-musl.tar.gz.sha256 ../linuxbuild/mcp_stdio
..\python\python.exe boot.py paired03 compare
..\python\python.exe -B ../guestapps/audit.py paired03/results/paired-v1
Pop-Location
```

## Hosted CI

The [first run on `4dfc24f`](https://github.com/DattaDhebe/dashdom/actions/runs/52162239918)
passed on Windows MSVC x86_64 and macOS ARM64. Both completed the Rust
checks, independent tests on the extracted package, Codex registration,
form workflow and 20-task smoke. macOS skipped the Python resource
accounting test because there is no Darwin sampling adapter.

Ubuntu passed its build, Rust checks, extracted MCP tests and Codex form.
Its temporary profile cleanup failed because a plugin marketplace clone
was still writing files. The probe now disables plugins only in its own
Codex processes. It still requires discovery of all 12 tools, the correct
answer, exact requests, session cleanup and a clean app server exit.
Follow the [test branch CI](https://github.com/DattaDhebe/dashdom/actions/workflows/ci.yml?query=branch%3Acodex%2Fdashdom-v1-check)
for the full rerun. The
[manual benchmark workflow](.github/workflows/benchmarks.yml) can be
used for a separate hosted comparison after the workflow is available.

