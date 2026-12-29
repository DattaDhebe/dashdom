# DashDOM v1.0.0 verification

The [release](https://github.com/DattaDhebe/dashdom/releases/tag/v1.0.0)
contains 29 files, including checksums. We compared all downloaded
files with their GitHub digests. We also checked the native executables
against the MCP bundle, npm archive and [five Python wheels](../../wheels/).
The [MCP Registry entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.0.0)
identifies the same bundle digest.

- [Installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52526797616) built the wheels, Debian and RPM packages, and local WinGet manifests.
- [Image jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52526797506) published Linux x64 and ARM64 images.
- [Installation tests](https://github.com/DattaDhebe/dashdom/actions/runs/52526797464) exercised Homebrew, Scoop and both Docker architectures.

The [Windows browser comparison](../../BENCHMARKS.md#browser-comparison-on-windows)
records 1,600 scored tasks per browser and separate memory samples.

## Hosted process measurements

![Startup, idle memory and executable size on six GitHub-hosted runners](hosted.svg)

[Release CI](https://github.com/DattaDhebe/dashdom/actions/runs/52523641141) measured five launches of the optimized executable on each shared GitHub runner. The five published executable digests match the corresponding measurements. Windows ARM64 was tested in CI only.

| Runner and log | Startup median (ms) | Idle median (MB) | Executable (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52523641141/job/162499072367) | 2.91 | 9.02 | 10.60 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52523641141/job/162499072353) | 3.39 | 7.48 | 9.64 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52523641141/job/162499072174) | 16.03 | 3.88 | 10.15 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52523641141/job/162499072257) | 10.81 | 5.73 | 9.99 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52523641141/job/162499072469) | 8.22 | 7.71 | 10.64 |
| [Windows ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52523641141/job/162499071798) (CI only) | 11.04 | 9.14 | 9.59 |

Startup includes process creation, MCP initialization and tool listing. Idle memory is the resident set or working set after 200 ms with no page loaded. Sizes use decimal MB. [All 30 samples](hosted.json) include hashes and thresholds. These measurements describe hosted runs and do not establish speed relative to other browsers.

## Local Windows x64 verification

The optimized GNU build from the [v1.0.0 source](https://github.com/DattaDhebe/dashdom/tree/v1.0.0)
had SHA-256 `06af51ea1bb815cc83190f86c58c3ad22c231761ea8e0776c160b592f14c10ac`.
The published Windows ZIP uses MSVC. After verifying the download,
we ran its executable against the CLI and MCP contract and all three
JavaScript controls. Both checks passed. The executable SHA-256 was
`f4812ae32fc71c40572ad6393d063f8c3caccac08c3abb6f9ecac9c4736d4062`.
The table below covers the local GNU build.

| Check | Result |
| --- | --- |
| Rust | 96 library, 4 CLI, 6 request cancellation, 114 MCP and one documentation test passed. Formatting and Clippy passed. |
| [CLI and MCP compatibility](../../STABILITY.md) | All 22 input schemas, selected replies and diagnostics passed. All eight offline tests passed. |
| [Playwright and CDP](../../../integrations/cdp/PLAYWRIGHT.md) | 12 Playwright, 18 locator, four action, six selector and four CDP tests passed, with zero skips. |
| [Windows worker checks](../../../integrations/isolation/) | 24 passed. Four Linux or Docker tests were skipped on Windows. Linux x64 CI ran the sandbox and Docker tests. |
| [URL constructor](urls.json) | 987 of 987 pinned cases passed with zero skips and zero regressions. |
| [Offline fixtures](fixtures.json) | DashDOM, Chrome for Testing, Edge and Playwright Firefox each passed all 20 cases. |
| [Setup pages](project.json) | All four engines passed all four installation and connection tasks on local copies of the v1.0.0 pages. |
| [JavaScript controls](js.json) | All four browsers produced the expected result on all three project pages with JavaScript enabled. All 12 script-disabled controls lacked the result. |
| [Workflow replies](workflow.json) | 320 correct extractions per mode. The workflow used 320 calls and 226,144 bytes. Compact navigation plus extraction used 640 calls and 295,278 bytes. |

These local documents contribute no credit toward the 90% website goal.
The [Playwright bridge](../../../integrations/cdp/PLAYWRIGHT.md)
still lacks layout, frames and other browser features. The standard
binary has no built-in OS sandbox.

## Public static extraction

On 29 December 2026, the [first-attempt audit](first.json) used the
optimized GNU executable above and attempted all 100 hosts in the
[public list](../../../benchmarks/compat/sites.csv). No earlier results
were reused. For each available document all four browsers processed
the same HTML locally with scripts off. The report stores results and
digests without the public page bodies.

| Browser | Original expectations | Previously reviewed expectations |
| --- | ---: | ---: |
| DashDOM 1.0.0 | 63/100 | 73/100 |
| Chrome for Testing 159.0.8154.112 | 63/100 | 73/100 |
| Edge 159.0.4402.78 | 63/100 | 73/100 |
| Playwright Firefox 162.0.1 | 63/100 | 73/100 |

![Static checks for v0.9.0 and v1.0.0. Unavailable sources rose from 24 to 26. Each run had 11 original misses and one reviewed miss.](../../../assets/public-pages.svg)

All four engines missed the same 11 original expectations. The
[previously reviewed checks](../site-audit/) left one shared mismatch
on `www.nasa.gov`. Ordered text agreed across all four browsers for
72 of 74 available pages. The exceptions were Open Library and the WTO.

Of the 26 unavailable sources, 11 involved robots rules or responses,
seven returned document redirects or forbidden responses, and eight had
connection, certificate or DNS errors. They receive no credit.
Compared with [v0.9.0](../v0.9.0/#public-static-extraction), DNS failed
for `go.dev` and the connection reset for `www.unesco.org`. Both had
previously passed. For the 74 hosts available in both runs, 41 pages
had identical digests and all 74 retained their pass or miss status.

This audit checks one static extraction per host. It cannot establish
the broader 90% target for live scripted sites. The browser adapters
time different operations, so these durations cannot measure speedup.
To verify the results offline from the project root, run
`python -B benchmarks/compat/score.py docs/results/v1.0.0/first.json`.
