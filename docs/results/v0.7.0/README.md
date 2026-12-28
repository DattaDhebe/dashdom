# DashDOM v0.7.0 compatibility results

These checks used the optimized Windows x64 GNU build from the
[v0.7.0 source](https://github.com/DattaDhebe/dashdom/tree/v0.7.0)
on 29 December 2026 in India. The Windows download uses MSVC and has
its own release checksum. The local GNU executable had SHA-256
`393ea9cc9ab0d611d7308d9bd75f3eacbcfd9a5cdded989740113a910fc54d4d`.

| Check | Observation |
| --- | --- |
| [Local page tasks](fixtures.json) | DashDOM, Chrome for Testing 159.0.8154.112, Edge 159.0.4402.78 and Playwright Firefox 162.0.1 each passed all 15 cases. Ten run JavaScript. The inputs match [the earlier audit](../site-audit/offline.json) byte for byte. |
| [URL constructors](urls.json) | DashDOM passed all 987 vectors with no skips. Case IDs and the data digest match the [clean baseline](../compat-windows/urls-current.json). |
| [Rust and MCP](../../DEVELOPMENT.md) | 91 library tests, 4 CLI tests, 102 MCP tests and one documentation test passed. |
| [Playwright and CDP](../../../integrations/cdp/PLAYWRIGHT.md) | 24 tests passed with the Python Playwright 1.66.1 client and the separate read-only bridge. The same tests also passed with the published Windows x64 ZIP. |
| [Agent discovery](../../../integrations/hosts/) | MCP Inspector 2.21.0 and Codex CLI 0.177.4 each discovered 19 tools in an isolated local configuration. |

The [Windows x64 download](https://github.com/DattaDhebe/dashdom/releases/tag/v0.7.0)
also passed four document policy tests and all 11 applicable worker tests.
The [Linux x64 release job](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379/job/162014744446)
covered the native Linux restrictions and Docker checks separately.
The Windows wheel and Node package installed the same executable as the ZIP.
Its SHA-256 is `bc4adb64cb2ecc6beaa96f8fb21c97e8c2af4c9105cd0fdc92aeb656c7f9c9ac`.

Use the [compatibility runner](../../../benchmarks/compat/) and the
[developer checks](../../DEVELOPMENT.md) to reproduce these tests. They
run against local documents. Elapsed times include different setup costs
and cannot be compared as browser speed measurements.

No new public collection was used to score this release. The
[prior paired audit](../site-audit/) covers static extraction on 73 of
100 candidate sites. Changing 11 expectations increased the scores in
all four engines. Broader compatibility and dedicated Linux hardware
performance still require separate measurements.

## Hosted process measurements

![DashDOM startup samples and median idle memory on six GitHub-hosted runners](hosted.svg)

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379)
launched five fresh MCP processes on each runner. The [raw data](hosted.json)
includes all 30 samples, per-job links, executable hashes and the results of
a separate automation check. All six runners passed 20 of 20 tasks on
the first attempt. The five distributed binaries match the measured SHA-256
hashes. Windows ARM64 is tested from source.

| Runner | Median startup | Median idle memory | Unpacked binary |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379/job/162014744446) | 3.60 ms | 8.78 MB | 10.43 MB |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379/job/162014744359) | 3.32 ms | 7.21 MB | 9.45 MB |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379/job/162014744333) | 9.91 ms | 7.61 MB | 10.46 MB |
| [Windows ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379/job/162014743873) | 11.12 ms | 8.92 MB | 9.41 MB |
| [Apple silicon](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379/job/162014744394) | 7.93 ms | 5.60 MB | 9.79 MB |
| [Intel Mac](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379/job/162014744431) | 10.54 ms | 3.76 MB | 9.97 MB |

[Startup](../../DEVELOPMENT.md#measure-the-engine) includes launching the
process, initializing MCP and listing tools. Memory was sampled 200 ms
later with no open page. Windows reports working set and the other systems
report RSS. One MB is 1,000,000 bytes. Linux and macOS also report CPU time
and peak memory for a separate launch through shutdown.

These figures describe the tested runs on shared hardware. They cannot
establish a speed ranking across processors or a comparison with another
browser. The [dedicated Linux runbook](../../DEDICATED_LINUX.md) covers the
separate paired experiment.
