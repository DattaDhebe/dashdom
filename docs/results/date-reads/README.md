# Reading a departure in local time

On 1 January 2027, DashDOM passed all five local date tasks. The previous
build passed only the UTC control. On the London page, an agent must
read the original departure, click **Show London time** and read the
summer time shown by the page. A browser that returns the original
timestamp after the click fails that check.

## Browser comparison

| Browser | UTC control | New York | Tokyo | London click | Tokyo weekday |
| --- | --- | --- | --- | --- | --- |
| [DashDOM 2eb7660](https://github.com/DattaDhebe/dashdom/commit/2eb76602ec3fb6e02031d7e1ce9aaf06b12d85ec) | Pass | Fail | Fail | Fail | Fail |
| [DashDOM b46792e](https://github.com/DattaDhebe/dashdom/commit/b46792e5fe366017f3a18b3493c495e811521bc0) | Pass | Pass | Pass | Pass | Pass |
| Chrome 159.0.8154.112 | Pass | Pass | Pass | Pass | Pass |
| Edge 159.0.4402.78 | Pass | Pass | Pass | Pass | Pass |
| Playwright Firefox 162.0.1 | Pass | Pass | Pass | Pass | Pass |
| Playwright WebKit 27.2 | Pass | Pass | Pass | Pass | Pass |

The [before](before.json) and [after](after.json) runs used identical
page bytes, expected answers and Chrome executable. Each page starts
with `Wait` when scripts are disabled. The [harness](../../../scripts/check_date_reads.py)
then enables JavaScript and checks the displayed answer. Each test
requires two page requests, with no other requests to the local server.

| Task | Required output |
| --- | --- |
| UTC control | `2026-07-01T07:25:00.000Z` |
| New York daylight saving transition, one minute apart | `01:59 → 03:00` |
| Same July departure in Tokyo | `2026/07/01 16:25` |
| Same departure in London after a click | `01/07/2026, 08:25` |
| Tokyo calendar rollover from 30 June UTC | `2026/7/1(水) 5:05:09` |

## Formatting across 28 locales

DashDOM matched **2,688 of 2,688** UTC results across 28 locales,
32 option sets and three instants. Each case compares both the formatted
string and the full ordered array returned by `formatToParts()`, including
whitespace. One MCP process navigated to 112 local pages. The
[matrix report](matrix.json) records input and output hashes, versions,
request counts and the exact locales and instants.

The [comparison](../../../scripts/check_locale_matrix.py) runs the same
function in page scripts and a separate Node.js 24.22.3 process. The
reference uses ICU 78.3 and CLDR 48.0, the same data source used to
generate DashDOM's regional patterns. This checks the implementation
against that reference. It does not establish complete ECMA-402 support.
The matrix excludes non-UTC zones, range formatting, calendars other
than Gregorian and exact `resolvedOptions()` metadata. See the
[formatter limits](../../SPEC.md#localized-dates-and-times).

## Regression checks

- [64/64 public reads](mcp.json) passed with the updated v2.1.1 desktop
  link. The schedule repeats Markdown and CSS reads four times on
  [eight URLs](../mcp-reads/cases.json). The five local tasks and the
  matrix add no passes to the [public website study](../../compat-summary.md).
- [Legacy clients](legacy.json) passed 22 schema checks and 11 loopback
  requests. [Python and Node.js Playwright](playwright.json) passed
  116 of 117 operations in both clients. The [attribute policy](../../../integrations/cdp/matrix/INPUT-STATE.md)
  still withholds `data-code` for `read.all`.
- The same executable passed all 987 pinned URL cases, React and Vue
  mounting and hydration, and five Angular and Lit tasks. On Windows,
  75 isolation and policy checks passed and seven were skipped.
- [500 scripted tabs](script-500.json) were open at the same time
  across 20 processes. All 3,000 tool calls and 1,500 requests completed.
  The highest of seven combined working set samples was 925.6 MiB at
  revisit, below the 1,024 MiB test limit. Shared pages can count more
  than once. All workers exited cleanly.

## Timing and private memory

The [paired comparison](paired.json) ran the standard 20 local tasks
80 times per build, excluding startup. These tasks differ from the
five date checks. A separate memory pass sampled 1,600 task boundaries
per build and can miss short peaks.

| Optimized Windows x64 GNU build | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| 2eb7660 | 81.79 ms | 118.13 ms | 8.99 MiB |
| b46792e | 85.12 ms | 139.79 ms | 9.04 MiB |

The newer build had a higher median and P95 in this run. Median
new-to-previous elapsed time ratios were 1.065 for the first 40 pairs
and 1.022 for the second 40. The 95% bootstrap intervals were
0.990–1.103 and 0.981–1.052. Both include 1, so the evidence is
inconclusive about a consistent change in speed.

The [raw samples](paired.jsonl.gz) come from a shared Windows host
running a separate endurance check once per minute. Both development
builds report version 2.1.1. Their source revisions and hashes distinguish
them from each other and from the released Windows MSVC binary.

## Reproduce

Verify the published files offline with Python 3.11 or later.

```sh
python -B scripts/test_date_reads.py
python -B scripts/check_date_reads.py --all-browsers --verify docs/results/date-reads/before.json docs/results/date-reads/after.json
python -B scripts/check_locale_matrix.py --verify docs/results/date-reads/matrix.json
python -B benchmarks/compat/scale.py --sha256 b245346960454126261ba1fb23be590d79897996958dfbc9e1375a12e29299ab --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/date-reads/script-500.json
python -B integrations/cdp/matrix/results.py docs/results/date-reads/playwright.json --require-target
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
```

For fresh checks, build the linked revisions separately. Use the same
harness and Chrome executable for both. Set `PREVIOUS`, `DASHDOM` and
`CHROME` to their executable paths and use new output paths. Install
Python Playwright with Firefox and WebKit, local Edge and full-ICU
Node.js 24.22.3. The first command saves the earlier failures and exits
nonzero, so run it separately.

```sh
python -B scripts/check_date_reads.py "$PREVIOUS" --chrome "$CHROME" --output before.json
python -B scripts/check_date_reads.py "$DASHDOM" --chrome "$CHROME" --all-browsers --output after.json
python -B scripts/check_date_reads.py --all-browsers --verify before.json after.json
node scripts/generate_date_patterns.mjs --check
python -B scripts/check_locale_matrix.py "$DASHDOM" --output matrix.json
python -B scripts/check_locale_matrix.py --verify matrix.json --binary "$DASHDOM"
```
