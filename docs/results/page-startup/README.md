# Page startup after the document API changes

[Development build 6a3a799](https://github.com/DattaDhebe/dashdom/commit/6a3a7995e8bfaff38781c79fe3fdd48fcefabaee)
passed [32 Markdown and 32 CSS checks](mcp.json). It used the same
[definitions and order](../mcp-reads/) as the updated v2.1.1 run, with
eight URLs, four rounds and no retries. Five URLs are DashDOM documentation.
The [Rust Book replay](mdbook.json) also found the active chapter and
selected theme after loading all eight scripts from the same 34 local files
as the [Chrome comparison](../document-256471c/). These checks do not
measure general website compatibility.

## What changed

QuickJS starts checking for unreachable cycles at 1 MiB per page.
The engine subsequently adjusts the threshold. Each page creates fewer
temporary arrays and property descriptors when installing browser constants
and the desktop profile. The hard JavaScript heap limit remains 32 MiB.
The [MCP test](../../../tests/mcp_stdio.rs) allocates 48 MiB in short-lived
cycles, checks that a live reference survives, then verifies that a single
96 MiB request fails and that another session remains usable.

## Three paired comparisons

The combined changes reduced the observed median relative to the
[document API build](../document-256471c/). The direct comparison with
the [v2.1.1 source](https://github.com/DattaDhebe/dashdom/commit/48b2e6520eba4cff2086258fd8ef36a97d53e4e4)
showed essentially equal elapsed times and a small increase in sampled
memory. All three comparisons used Windows x64 GNU release builds compiled
with Rust 1.101.0. The [published Windows ZIP measurements](../v2.1.1/)
use MSVC and a different comparison.

Each pair shows baseline → candidate for 20 warm tasks and the highest
sampled private memory. The threshold-only experiment uses the change
in `src/script.rs` without the JavaScript edits.

| Baseline → candidate | Median ms | P95 ms | MiB | Raw samples |
| --- | ---: | ---: | ---: | --- |
| [256471c → threshold only](threshold.json) | 49.10 → 47.85 | 57.17 → 57.81 | 7.60 → 7.70 | [Replay](threshold.jsonl.gz) |
| [256471c → 6a3a799](combined.json) | 49.63 → 48.07 | 60.38 → 57.13 | 8.34 → 8.77 | [Replay](combined.jsonl.gz) |
| [v2.1.1 source → 6a3a799](overall.json) | 48.10 → 48.09 | 57.42 → 55.84 | 7.54 → 7.66 | [Replay](overall.jsonl.gz) |

Each row used two 40-round schedules, reversing the order in which
workers started. The harness checked 1,600 timed tasks per executable
and sampled memory separately at 1,600 task boundaries. Sampling can miss
short spikes. This shared Windows 11 host also ran an endurance check once
per minute. Compare builds within a row because machine activity varies.

| Candidate relative to baseline | Schedule 1, median ratio [95% interval] | Schedule 2 |
| --- | ---: | ---: |
| Threshold only vs 256471c | 0.975 [0.957, 1.002] | 0.970 [0.913, 1.011] |
| Combined vs 256471c | 0.966 [0.925, 0.988] | 0.950 [0.926, 0.998] |
| Combined vs v2.1.1 source | 0.986 [0.965, 1.040] | 0.994 [0.941, 1.055] |

Ratios below 1 mean shorter elapsed time. Only the combined changes
against 256471c had bootstrap intervals below 1 in both schedules.
The measurements cannot separate the contribution of each JavaScript edit.

## 500 simultaneous tabs

On the same Windows development build, 20 native processes each hosted
25 tabs. The loopback server received all 500 opening requests before
releasing the first response. Every original tab stayed open until its
state had been checked. Both trials completed 1,500 distinct GETs and
3,000 tool calls, with no fixture errors. All 20 workers exited cleanly.

![Peak sampled working memory across 20 workers was 818 MiB with JavaScript and 251 MiB with scripts off. Both peaked on revisit.](working-set.svg)

| Trial | Live tabs | Check after opening | Elapsed | Peak sampled working set | Budget |
| --- | ---: | --- | ---: | ---: | ---: |
| [JavaScript on](scripted-500.json) | 500 | Click and verify each tab’s state | 2.948 s | 818.0 MiB | 1,024 MiB |
| [Scripts off](static-500.json) | 500 | Snapshot each original URL | 1.838 s | 251.2 MiB | 512 MiB |

Each row is one trial including startup. Each bar is the sum of the
workers’ working sets after that step. Shared memory may count more
than once, and the seven samples can miss brief spikes. These totals
differ from private memory in the paired timing experiments.

The button reads a page variable, cookie, history, local storage and
session storage. Revisits must retain the right values. Closing and
reusing the tab ID must clear them. In a separate [ten-round check](scripted-100.json),
four workers passed all 1,000 scripted sessions, 100 at a time.
These short [loopback tests](../../../benchmarks/compat/SCALE.md) provide
no duration or distributed deployment guarantee.

The same binary passed the [v1.0.0 client replay](legacy.json) with
22 tool schemas and 11 requests. Both Playwright clients passed
[116 of 117 operations](playwright.json). The bridge continues to
withhold the [protected attribute](../../../integrations/cdp/matrix/INPUT-STATE.md)
in `read.all`.

## Verify offline

Run these checks from the repository root with Python 3.11 or newer.
The tests replay the compressed samples, check the executable digests and
compare the published answers with the original schedule.

```sh
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B benchmarks/compat/scale_chart.py --check
python -B integrations/cdp/matrix/results.py docs/results/page-startup/playwright.json --require-target
python -B scripts/compare_builds.py --replay docs/results/page-startup/overall.jsonl.gz
```
