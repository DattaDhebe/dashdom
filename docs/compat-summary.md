# Compatibility evidence

These historical runs used different builds and tasks. The broader 90% website target remains unverified.

## Public reads

The [v1.0.0 static replay](results/v1.0.0/first.json) obtained 74 of 100 pages. All four engines passed the same 63 original checks and 73 reviewed checks. Both counts keep unavailable pages in the denominator. JavaScript was disabled.

Each DashDOM run fetched fresh responses for the same 100 sites. Each HTML control used the response from its own scripted read.

| Build and policy | HTML controls | Clean matches | Partial matches | Clean matches absent from HTML |
| --- | ---: | ---: | ---: | ---: |
| [v1.0.0 strict](results/web-reads/baseline.json) | 83/100 | 17/100 | 0/100 | 0/100 |
| [v1.0.0 recovery](results/web-reads/recovery.json) | 85/100 | 16/100 | 32/100 | 0/100 |
| [v2 preview recovery](results/web-reads/ac42533.json) | 86/100 | 18/100 | 33/100 | 0/100 |
| [v2.0.1 recovery](results/web-reads/988061b.json) | 86/100 | 16/100 | 48/100 | 0/100 |
| [Development 256471c](results/web-reads/256471c.json) | 84/100 | 18/100 | 45/100 | 0/100 |
| [Development bbfa588](results/web-reads/bbfa588.json) | 82/100 | 16/100 | 43/100 | 0/100 |
| [Development 00e2b0d](results/web-reads/00e2b0d.json) | 84/100 | 17/100 | 48/100 | 0/100 |
| [Development 6b82827](results/web-reads/6b82827.json) | 84/100 | 18/100 | 46/100 | 0/100 |
| [Development 5a448ef](results/web-reads/5a448ef.json) | 85/100 | 17/100 | 48/100 | 0/100 |
| [Development 0cdcfcc](results/web-reads/0cdcfcc.json) | 84/100 | 17/100 | 48/100 | 0/100 |

A clean match found the phrase without a recorded script issue. Partial matches found it despite an issue and stay out of the clean count. The v2.0.1 run used wider diagnostics for failed module dependencies, delayed script failures and startup listener errors. Both reporting coverage and live responses can change the counts. These runs tested text retrieval only. The [300-workflow study](../benchmarks/compat/ROSTER.md) needs separate first attempts with all four engines.

## Local checks

Each row counts matches to a fixed expectation. The last column counts cases passed by every engine. These tests contribute zero public website results.

| Suite | DashDOM | Chrome | Edge | Firefox | All four |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Named control interactions](results/interactions/windows-57.json) | 57/57 | 57/57 | 57/57 | 57/57 | 57/57 |
| [MutationObserver and Response](results/web-api/after.json) | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |
| [Custom elements](results/web-api/components.json) | 8/8 | 7/8 | 7/8 | 8/8 | 7/8 |
| [Custom element promise timing](results/web-api/definition-after.json) | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| [Storage, UTF-8 and response readers](results/web-api/data-after.json) | 24/24 | 24/24 | 24/24 | 24/24 | 24/24 |
| [SPA history](results/web-api/history.json) | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| [IndexedDB](results/web-api/indexed.json) | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| [Locale identifiers](results/web-api/locale-after.json) | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 |
| [WPT Encoding in window documents](results/web-api/wpt-encoding.json) | 17/17 | 17/17 | 17/17 | 17/17 | 17/17 |

Chrome and Edge differed from the expected result for `component-html`.

## Playwright

Each non-rendering operation requires a pass in both Python and Node.js.

- [DashDOM bridge](results/playwright/dashdom.json) passed 116/117 operations. Outstanding operations include `read.all`.
- [Chrome for Testing](results/playwright/chromium.json) passed 117/117 operations.
