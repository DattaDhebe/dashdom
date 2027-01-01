# Loading the range API only when needed

A page that never asks for a selection can now skip loading the
range module. QuickJS copies nested functions into the page runtime
when their module loads. The [new installer](../../../ARCHITECTURE.md#javascript-startup)
keeps the range code in a separate precompiled module. The first call
loads it synchronously within the page’s existing time and heap limits.

[Previous build ac3d891](https://github.com/DattaDhebe/dashdom/commit/ac3d8917ef2e6fa50477a048ed06fc0a832db716) · [New build 0a3d0ef](https://github.com/DattaDhebe/dashdom/commit/0a3d0ef83e06d9d2ab2e2c4b56c546a903c08783)

## 500 simultaneous scripted tabs

We ran two pairs of trials on the same shared Windows x64 machine on
1 January 2027. We reversed the order for the second pair. Each trial
opened 500 tabs across 20 worker processes. The page uses JavaScript
without requesting a selection. We checked the state of every tab
after a click and a revisit, then closed, reopened and released the tabs.
All four runs finished 3,000 tool calls and 1,500 requests each.
Every worker exited cleanly.

| Order | Previous peak | On-demand peak | Difference |
| --- | ---: | ---: | ---: |
| Previous, then on demand | [981.44 MiB](previous-first.json) | [991.34 MiB](deferred-first.json) | +9.89 MiB |
| On demand, then previous | [1,008.31 MiB](previous-second.json) | [967.90 MiB](deferred-second.json) | −40.41 MiB |

At first open, the combined working set was lower with on-demand
loading in both pairs. It fell from 891.56 to 884.77 MiB in the
first pair and from 892.32 to 868.03 MiB in the second. In all
four trials, the highest sample came on the first revisit. The
opposite signs above mean we cannot claim a consistent peak reduction.
Differences use unrounded byte counts.

Each peak is the largest sum of process working sets across seven
samples. This can double-count shared pages and miss short peaks.
The test limit was 1,024 MiB each time. The [earlier single trial](../script-500.json)
that prompted this comparison is separate. The paired results cover
pages that skip the module. Pages using ranges still pay to load it.

## What the module costs

The [QuickJS test](../../../../src/script.rs) loads the core installer
and retains it in one fresh runtime. It measures the heap after
collection, loads only the range module, collects again and measures
the difference. In a Windows x64 GNU debug build, the module added
**38,759 bytes** to QuickJS’s heap estimate, including **8,981 bytes**
of bytecode across 103 functions. This isolates the cost of loading
the module before its factory runs. It does not measure an operating
system process or predict a fixed saving per tab.

```sh
cargo test --lib --locked deferred_range_bytecode_is_absent -- --nocapture
```

## Correctness

- All five engines passed the [four local selection workflows](after.json)
  and agreed on [560 range positions across 35 edits](edits.json).
  The [original comparison](../) describes the inputs and checks.
- New [integration tests](../../../../tests/mcp_stdio/selection.rs) verify
  that first access inside a promise callback preserves callback order.
  Two active tabs keep their prototypes and selected text independent.
- [All 64 public reads](mcp.json) passed on the eight-URL schedule.
  These tests do not establish broad website compatibility.
- [The two Playwright clients](playwright.json) each passed 116/117.
  The attribute policy still limits `read.all`. All 22 legacy tool
  schemas and 11 [client requests](legacy.json) passed.
- The same build passed 987 URL cases, React, Vue, Angular and Lit
  checks, media, inline frame and binary reads and 2,688 UTC formatting
  comparisons. Windows policy tests recorded 75 passes and seven skips.

## Timing and private memory

The [paired trial](paired.json) ran the standard 20 local tasks 80
times per build, excluding startup. Separate sampling recorded private
memory at 1,600 task boundaries per build. The [raw data](paired.jsonl.gz)
identifies each optimized Windows GNU executable by its hash. Both
report version 2.1.1. A separate endurance test ran every minute.

| Build | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| ac3d891 | 134.27 ms | 168.58 ms | 10.72 MiB |
| 0a3d0ef | 131.81 ms | 152.32 ms | 9.18 MiB |

The median ratios of new to previous elapsed time were
0.9784 (0.9674–1.0073) and 0.9759 (0.9390–1.0002) over two schedules of
40 pairs. Both 95% bootstrap intervals contain 1. The trial showed
a lower sampled private memory peak and no conclusive speed change.

## Reproduce

Check the published data from the repository root with Python 3.11 or
later. The comparison tests replay the paired data, match all four
500-tab reports to the two binaries and verify their order.

```sh
python -B scripts/check_selection_reads.py --all-browsers --verify docs/results/selection-reads/before.json docs/results/selection-reads/on-demand/after.json
python -B scripts/check_range_edits.py --all-browsers --verify docs/results/selection-reads/on-demand/edits.json
python -B integrations/cdp/matrix/results.py docs/results/selection-reads/on-demand/playwright.json --require-target
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
```

To repeat the 500-tab runs, build the two linked revisions and set
`PREVIOUS` and `DASHDOM` to their executable paths. Run from the newer
checkout with the benchmark dependencies installed.

```sh
for browser in "$PREVIOUS" "$DASHDOM" "$DASHDOM" "$PREVIOUS"
do
  python -B benchmarks/compat/scale.py --dashdom "$browser" --javascript --sessions 500 --max-rss-mib 1024 --run
done
```

Use the same browser versions and local pages for the
[selection checks](../#reproduce). The [paired timing script](../../../../scripts/compare_builds.py)
runs the separate 20-task workload.
