# Keeping a text selection through an edit

When a page changes a departure time from **07:25** to **08:25**, a
selection across nested elements should reflect the new time without
picking up the adjacent text. Two other checks use the Copy buttons
from DashDOM’s [installation](../../install.html?method=brew) and
[agent setup](../../agents.html?agent=codex) pages. If the clipboard
refuses a write, the page should leave both command lines selected
for manual copying.

| Browser | Text control | Change time | Homebrew setup | Codex setup |
| --- | --- | --- | --- | --- |
| [DashDOM a43c3b1](https://github.com/DattaDhebe/dashdom/commit/a43c3b18eef8074ea3bb33d2d51e9e151d93f2bd) | Pass | Fail | Fail | Fail |
| [DashDOM ac3d891](https://github.com/DattaDhebe/dashdom/commit/ac3d8917ef2e6fa50477a048ed06fc0a832db716) | Pass | Pass | Pass | Pass |
| Chrome 159.0.8154.112 | Pass | Pass | Pass | Pass |
| Edge 159.0.4402.78 | Pass | Pass | Pass | Pass |
| Playwright Firefox 162.0.1 | Pass | Pass | Pass | Pass |
| Playwright WebKit 27.2 | Pass | Pass | Pass | Pass |

The [before](before.json) and [after](after.json) runs on 1 January
2027 used the same local pages, answers and reference browser versions.
Both used the revised agent setup page. It checks visibility through
the document tree and consults `getClientRects()` when available.
The [test harness](../../../scripts/check_selection_reads.py) blocks
external requests and runs each page with scripts disabled first.

- The text control reads **G24 07:25 Platform 3** without a range.
- The live selection starts after a train emoji and a space. It ends
  before “closes soon”. Changing only the time must update the selected
  text to **G24 08:25 Platform 3**.
- The setup checks click **Copy** after the page loads. A mock clipboard
  rejects exactly one write. Each check compares the attempted write,
  displayed command, selection, range text and manual copying hint.
  Only the selection string normalizes Windows CRLF to LF. Range text
  must match exactly. The test neither executes commands nor touches the system clipboard.

## How a range moves

The [edit comparison](../../../scripts/check_range_edits.py) creates
16 collapsed ranges before each of 35 edits. It checks both containers,
both offsets and whether each range remains collapsed. All five engines
agreed on [560 of 560 positions](edits.json). These are positions on
local pages. They add no credit to the [100-site study](../web-reads/).

Two edits initially exposed a bug. Inserting a node before itself or
replacing it with itself left the DOM order unchanged, yet the reference
browsers moved ranges out of the node. DashDOM now updates those ranges
and reports both removal and insertion to mutation observers.

The [integration tests](../../../tests/mcp_stdio/selection.rs) also cover
partial branches, surrogate pairs, empty fragments, rejected edits,
selection direction and separate frame selections. The
[API guide](../../SPEC.md#dom-ranges-and-selections) explains the
limits. Selected text follows DOM order without layout, and scripts
gain no access to the system clipboard.

## Regression checks

- [64/64 public reads](mcp.json) passed. The schedule covers 32 Markdown
  checks and 32 CSS checks over four rounds on eight URLs. Five URLs
  belong to DashDOM's documentation.
- [Legacy clients](legacy.json) passed 22 schema checks and 11 loopback
  requests. [Python and Node.js Playwright](playwright.json) passed 116
  of 117 operations in both clients. The [attribute policy](../../../integrations/cdp/matrix/INPUT-STATE.md)
  withholds `data-code` on `read.all`.
- The optimized Windows build also passed all 987 URL cases, the
  React, Vue, Angular and Lit checks, the frame, media and binary reads,
  and 2,688 UTC formatting comparisons across 28 locales. On Windows, 75 policy
  checks passed and seven were skipped.
- [500 scripted tabs](script-500.json) shared 20 processes. All 3,000
  tool calls and 1,500 requests completed. The highest of seven
  combined working set samples was 1,002.7 MiB, below the 1,024 MiB
  limit. The sum can count shared pages more than once. All workers
  exited cleanly.

## Timing and memory

The [paired trial](paired.json) compared two optimized Windows x64 GNU
development builds on a shared machine running a separate endurance
check every minute. Both report version 2.1.1. The hashes in the
[raw samples](paired.jsonl.gz) distinguish the binaries. Each ran the
standard 20 local tasks 80 times, excluding startup. A separate memory
pass recorded 1,600 samples per build at task boundaries. Short peaks
can fall between samples.

| Source | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| a43c3b1 | 120.20 ms | 178.32 ms | 10.60 MiB |
| ac3d891 | 122.48 ms | 186.74 ms | 9.66 MiB |

The median ratios of new to previous time were **1.015 (0.973–1.042)**
and **1.037 (0.994–1.072)** in the two schedules of 40 matched pairs.
Each 95% bootstrap interval includes 1. This run did not establish
a change in speed. The highest private memory sample fell on the
20-task test, while the separate 500-tab run used more memory.

The [previous 500-tab test](../media-fallback/script-500.json) reached
949.6 MiB. The latest sample of 1,002.7 MiB left only 21.3 MiB under
the test limit. Each build ran that workload once. A combined working
set across 20 processes measures something different from the private
memory of one process.

The [follow-up comparison](on-demand/) measures how loading the range
module on first use affects these costs and repeats all four workflows.

## Reproduce

To replay the reports offline, use Python 3.11 or later.

```sh
python -B scripts/test_selection_reads.py
python -B scripts/test_range_edits.py
python -B scripts/check_selection_reads.py --all-browsers --verify docs/results/selection-reads/before.json docs/results/selection-reads/after.json
python -B scripts/check_range_edits.py --all-browsers --verify docs/results/selection-reads/edits.json
python -B benchmarks/compat/scale.py --sha256 5e1c5a168fdfd6df2684987d3727c0ac28f0ac49e08c6927b219731d94462871 --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/selection-reads/script-500.json
python -B integrations/cdp/matrix/results.py docs/results/selection-reads/playwright.json --require-target
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
```

To repeat the comparison, build both linked revisions separately.
Run these commands in the checkout of `ac3d891` so both builds
read the same setup pages. Point `PREVIOUS`, `DASHDOM` and `CHROME`
to the three executables. Install Python Playwright with Firefox
and WebKit, plus local Edge. Use fresh output paths. Run the first
command separately. It records the previous failures and exits nonzero.

```sh
python -B scripts/check_selection_reads.py "$PREVIOUS" --chrome "$CHROME" --all-browsers --output before.json
python -B scripts/check_selection_reads.py "$DASHDOM" --chrome "$CHROME" --all-browsers --output after.json
python -B scripts/check_selection_reads.py --all-browsers --verify before.json after.json
python -B scripts/check_range_edits.py "$DASHDOM" --chrome "$CHROME" --all-browsers --output edits.json
python -B scripts/check_range_edits.py --all-browsers --verify edits.json --binary "$DASHDOM"
```

For timing and memory, follow the [paired build procedure](../../../scripts/compare_builds.py).
