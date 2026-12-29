# DashDOM v0.8.0 verification

These checks used an optimized Windows x64 GNU build of the
[v0.8.0 source](https://github.com/DattaDhebe/dashdom/tree/v0.8.0) on
29 December 2026. Its SHA-256 was
`4e11d7249b6c13a28acb496d8bedb0b148658123c64ee8d165089d3ed0cb7a52`.
The Windows x64 download uses MSVC and has its own digest.

| Check | Result |
| --- | --- |
| [Local browser tasks](fixtures.json) | DashDOM, Chrome for Testing 159.0.8154.112, Edge 159.0.4402.78 and Playwright Firefox 162.0.1 each passed 15/15. |
| [Two real setup pages](project.json) | Each engine passed 4/4 tasks on the deployed v0.7.0 page copies. DashDOM previously passed [2/4](../site-audit/v070-project-pages.json). The agent page builds a list with `new Option()` and `select.add()`. |
| [URL constructor](urls.json) | 987/987 pinned cases passed, with zero skips or regressions. |
| [Rust](../../DEVELOPMENT.md) | 91 library, 4 CLI, 107 MCP and one documentation test passed. |
| [Playwright and CDP](../../../integrations/cdp/PLAYWRIGHT.md) | 30 Playwright tests and four additional read-only CDP tests passed on Windows. The Windows job check is platform specific. |
| [Windows jobs](../../../integrations/isolation/#native-windows-jobs) | 16 worker tests passed and four Linux or container checks were skipped locally. |
| [Dedicated benchmark tooling](../../DEDICATED_LINUX.md) | 19 offline tests passed. Physical Linux measurements are pending. |

The [local checks](../../../benchmarks/compat/) use fixed documents and
separate setup costs. Their elapsed times cannot establish relative
browser speed. The two setup pages belong to this project and contribute
no credit toward the public website target.

The [public collection](../site-audit/v070.md) used the previous Windows
release, with scripts disabled. Only 32 of 100 hosts provided usable
documents on the first attempt. A follow-up covered 38 additional hosts.
Neither run establishes 90% compatibility with live websites.
