# Windows x64 release downloads

Each row uses the executable from the published ZIP. The median and 95th percentile (P95)
measure 20 local tasks per warm round. A browser column divides that browser's median
by DashDOM's median **within the same run**. For example, 10× means ten times as long.

| Release | Median | P95 | Private memory | Chrome | Edge | Brave | Firefox | WebKit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [v2.1.1](#v211) | 68.9 ms | 82.4 ms | 7.6 MiB | 8.4× | 10.9× | 10.2× | 12.3× | 6.6× |
| [v2.1.0](#v210) | 69.5 ms | 92.1 ms | 7.7 MiB | 9.4× | 12.0× | 11.4× | 12.1× | 7.4× |
| [v2.0.2](#v202) | 128.2 ms | 331.5 ms | 9.1 MiB | 9.2× | 12.5× | 11.6× | 14.7× | 7.5× |
| [v2.0.1](#v201) | 135.7 ms | 189.7 ms | 7.8 MiB | 9.0× | 12.3× | 11.8× | 15.1× | 7.7× |
| [v2.0.0](#v200) | 134.4 ms | 290.7 ms | 8.0 MiB | 9.5× | 13.2× | 11.8× | 15.7× | 8.1× |
| [v1.9.0](#v190) | 147.9 ms | 226.7 ms | 7.7 MiB | 10.2× | 13.3× | 13.1× | 19.0× | 8.4× |
| [v1.8.0](#v180) | 256.8 ms | 524.1 ms | 8.2 MiB | 8.3× | 9.4× | 10.3× | 22.3× | 8.9× |

Every browser returned 1,600 correct answers over 80 rounds. DashDOM used MCP.
Chrome for Testing, Edge, Brave, Playwright Firefox and Playwright WebKit used
Playwright. Startup is excluded. Private memory is the highest sampled private
commit in a separate trial. Short peaks can fall between samples.

All seven Windows 11 trials used the same Playwright version.
In the v1.8.0 through v2.1.0 trials, the host also ran endurance tests.
All five reference browser executables had matching hashes across the runs.
System load varied. Differences between rows cannot isolate the effect of a code change.
The ratios describe this [local workload](../../../benchmarks/workload.py) only.
Read the [method](../../BENCHMARKS.md) before comparing releases.

The separate [Playwright checks](../../../integrations/cdp/matrix/) use a matching
bridge and require a pass in both Python and Node. The [Chrome reference](../playwright/chromium.json)
passed all 117 operations. This measures the fixed non-rendering API set only.

## v2.1.1

![v2.1.1 on Windows. Median time relative to DashDOM. Chrome for Testing 8.4×, Microsoft Edge 10.9×, Brave 10.2×, Firefox (Playwright) 12.3×, WebKit (Playwright) 6.6×.](v2.1.1/browser-times.svg)

[Package hashes](../v2.1.1/packages.json) · [Independent sessions](v2.1.1/sessions-windows.json) ·
[Playwright 116/117](v2.1.1/playwright.json) ·
[Timing](v2.1.1/timing/report.json) · [Raw tasks](v2.1.1/timing/raw.jsonl.gz) ·
[Memory](v2.1.1/memory/report.json) · [Raw memory samples](v2.1.1/memory/samples.jsonl.gz)

## v2.1.0

![v2.1.0 on Windows. Median time relative to DashDOM. Chrome for Testing 9.4×, Microsoft Edge 12.0×, Brave 11.4×, Firefox (Playwright) 12.1×, WebKit (Playwright) 7.4×.](v2.1.0/browser-times.svg)

[Package hashes](../v2.1.0/packages.json) · [Independent sessions](v2.1.0/sessions-windows.json) ·
[Playwright 116/117](v2.1.0/playwright.json) ·
[Timing](v2.1.0/timing/report.json) · [Raw tasks](v2.1.0/timing/raw.jsonl.gz) ·
[Memory](v2.1.0/memory/report.json) · [Raw memory samples](v2.1.0/memory/samples.jsonl.gz)

## v2.0.2

![v2.0.2 on Windows. Median time relative to DashDOM. Chrome for Testing 9.2×, Microsoft Edge 12.5×, Brave 11.6×, Firefox (Playwright) 14.7×, WebKit (Playwright) 7.5×.](v2.0.2/browser-times.svg)

[Package hashes](../v2.0.2/packages.json) · [Independent sessions](v2.0.2/sessions-windows.json) ·
[Playwright 116/117](v2.0.2/playwright.json) ·
[Timing](v2.0.2/timing/report.json) · [Raw tasks](v2.0.2/timing/raw.jsonl.gz) ·
[Memory](v2.0.2/memory/report.json) · [Raw memory samples](v2.0.2/memory/samples.jsonl.gz)

## v2.0.1

![v2.0.1 on Windows. Median time relative to DashDOM. Chrome for Testing 9.0×, Microsoft Edge 12.3×, Brave 11.8×, Firefox (Playwright) 15.1×, WebKit (Playwright) 7.7×.](v2.0.1/browser-times.svg)

[Package hashes](../v2.0.1/packages.json) · [Independent sessions](v2.0.1/sessions-windows.json) ·
[Playwright 116/117](v2.0.1/playwright.json) ·
[Timing](v2.0.1/timing/report.json) · [Raw tasks](v2.0.1/timing/raw.jsonl.gz) ·
[Memory](v2.0.1/memory/report.json) · [Raw memory samples](v2.0.1/memory/samples.jsonl.gz)

## v2.0.0

![v2.0.0 on Windows. Median time relative to DashDOM. Chrome for Testing 9.5×, Microsoft Edge 13.2×, Brave 11.8×, Firefox (Playwright) 15.7×, WebKit (Playwright) 8.1×.](v2.0.0/browser-times.svg)

[Package hashes](../v2.0.0/packages.json) · [Independent sessions](v2.0.0/sessions-windows.json) ·
[Playwright 116/117](v2.0.0/playwright.json) ·
[Timing](v2.0.0/timing/report.json) · [Raw tasks](v2.0.0/timing/raw.jsonl.gz) ·
[Memory](v2.0.0/memory/report.json) · [Raw memory samples](v2.0.0/memory/samples.jsonl.gz)

## v1.9.0

![v1.9.0 on Windows. Median time relative to DashDOM. Chrome for Testing 10.2×, Microsoft Edge 13.3×, Brave 13.1×, Firefox (Playwright) 19.0×, WebKit (Playwright) 8.4×.](v1.9.0/browser-times.svg)

[Package hashes](../v1.9.0/packages.json) · [Independent sessions](v1.9.0/sessions-windows.json) ·
[Playwright 116/117](v1.9.0/playwright.json) ·
[Timing](v1.9.0/timing/report.json) · [Raw tasks](v1.9.0/timing/raw.jsonl.gz) ·
[Memory](v1.9.0/memory/report.json) · [Raw memory samples](v1.9.0/memory/samples.jsonl.gz)

## v1.8.0

![v1.8.0 on Windows. Median time relative to DashDOM. Chrome for Testing 8.3×, Microsoft Edge 9.4×, Brave 10.3×, Firefox (Playwright) 22.3×, WebKit (Playwright) 8.9×.](v1.8.0/browser-times.svg)

[Package hashes](../v1.8.0/packages.json) · [Independent sessions](v1.8.0/sessions-windows.json) ·
[Playwright 116/117](v1.8.0/playwright.json) ·
[Timing](v1.8.0/timing/report.json) · [Raw tasks](v1.8.0/timing/raw.jsonl.gz) ·
[Memory](v1.8.0/memory/report.json) · [Raw memory samples](v1.8.0/memory/samples.jsonl.gz)

## Replay the evidence

Run `python -B scripts/compare_windows_releases.py` from the repository root.
It replays the raw data, checks the executable against both the published package
record and the Windows runner, and checks ten overlapping sessions per release.
Pass `--render` to regenerate these tables and animations.
