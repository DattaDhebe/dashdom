# Reading an inline frame

A ticket page prepares **E12 Platform 7** in a hidden frame and copies it
to the main page. The draft then changes to “Expired”. An agent must
still read the original ticket from the main page. This was one of four
newly passing tasks on 1 January 2027.

## Browser comparison

| Browser | Parser control | Write twice | Copy ticket | Click preview | Reinsert |
| --- | --- | --- | --- | --- | --- |
| [DashDOM b46792e](https://github.com/DattaDhebe/dashdom/commit/b46792e5fe366017f3a18b3493c495e811521bc0) | Pass | Fail | Fail | Fail | Fail |
| [DashDOM 5a448ef](https://github.com/DattaDhebe/dashdom/commit/5a448ef8d3e963e779048268d963cb2e093cd7a8) | Pass | Pass | Pass | Pass | Pass |
| Chrome 159.0.8154.112 | Pass | Pass | Pass | Pass | Pass |
| Edge 159.0.4402.78 | Pass | Pass | Pass | Pass | Pass |
| Playwright Firefox 162.0.1 | Pass | Pass | Pass | Pass | Pass |
| Playwright WebKit 27.2 | Pass | Pass | Pass | Pass | Pass |

The [before](before.json) and [after](after.json) runs used identical
pages and expected answers. All four reference browsers passed both
runs. The [harness](../../../scripts/check_frame_reads.py) makes two
requests per task on loopback. It first checks for `Wait` with scripts
disabled, then reads the result with scripts enabled. The preview also
requires a click and a new answer without a third request.

| Task | What the page does | Expected text |
| --- | --- | --- |
| Parser control | Parse a timetable with `DOMParser` and resolve its relative link | `North · G24 · /boards/express` |
| Write twice | Write the same header and body separately to the frame document, then close it | `North · G24 · /boards/express` |
| Copy ticket | Import a node, then edit the original | `E12 Platform 7` |
| Click preview | Read the first departure and click **Show London time** | `UTC 07:25` then `London 08:25` |
| Reinsert | Remove the frame and insert it again with a fresh document | `Inbound → Outbound` |

These tests exercise parent scripts working with local documents.
[Inline frames](../../SPEC.md#inline-iframe-documents) have a limited
window interface. They cannot execute child scripts or navigate to a
network URL. The [integration tests](../../../tests/mcp_stdio/inline_frames.rs)
also cover `srcdoc`, access limits, event delivery and split HTML tokens.
The five tasks earn no credit in the [100-site study](../web-reads/).

## Regression checks

- [64/64 public reads](mcp.json) passed in one complete run. The schedule
  repeats 32 Markdown and 32 CSS checks across eight URLs, including
  five from DashDOM’s documentation. An earlier attempt timed out after
  four successful reads while other tests were running. We restarted
  the entire schedule with the same timeouts and expected answers.
- [Legacy clients](legacy.json) passed 22 schema checks and 11 loopback
  requests. [Python and Node.js Playwright](playwright.json) passed
  116 of 117 operations in both clients. The [attribute policy](../../../integrations/cdp/matrix/INPUT-STATE.md)
  withholds `data-code` for `read.all`.
- The same executable passed 987 URL cases, React and Vue checks, the
  Angular and Lit tasks, binary reads and all 2,688 UTC formatting
  comparisons across 28 locales. On Windows, 75 isolation and policy
  checks passed and seven were skipped.
- [500 scripted tabs](script-500.json) were open simultaneously across
  20 processes. All 3,000 tool calls and 1,500 requests completed. The
  highest of seven combined working set samples was 941.7 MiB at revisit,
  below the 1,024 MiB limit. This sum can count shared pages more than
  once. All workers exited cleanly.

## Timing and private memory

The [paired comparison](paired.json) ran the standard 20 local tasks
80 times per optimized Windows x64 GNU build, excluding startup. These
tasks differ from the five frame checks. A separate memory pass sampled
1,600 task boundaries per build and can miss short peaks.

| Source | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| b46792e | 110.18 ms | 151.00 ms | 9.22 MiB |
| 5a448ef | 109.70 ms | 138.72 ms | 9.14 MiB |

Median new-to-previous elapsed time ratios were 0.975 for the first 40
pairs and 0.998 for the second 40. Both 95% bootstrap intervals include
1 (0.949–1.012 and 0.977–1.033). These measurements do not establish a
consistent speed change.

The [raw samples](paired.jsonl.gz) come from a shared Windows machine
running a separate endurance check every minute. Both development builds
report version 2.1.1. Their source revisions and binary hashes distinguish
them from each other and from the released Windows MSVC executable.

## Reproduce

Check the archived results offline with Python 3.11 or later.

```sh
python -B scripts/test_frame_reads.py
python -B scripts/check_frame_reads.py --all-browsers --verify docs/results/frame-reads/before.json docs/results/frame-reads/after.json
python -B benchmarks/compat/scale.py --sha256 9dcb53ec4df29d03d66da194930314c67b6fab9dc51a2b197092b56869811f56 --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/frame-reads/script-500.json
python -B integrations/cdp/matrix/results.py docs/results/frame-reads/playwright.json --require-target
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
```

For fresh measurements, build the linked revisions separately. Set
`PREVIOUS`, `DASHDOM` and `CHROME` to the respective executable paths.
Install Python Playwright with Firefox and WebKit, plus local Edge.
Use the same harness and browsers for both runs and choose new output
paths. Run the first command separately. It saves the earlier failures
and exits nonzero.

```sh
python -B scripts/check_frame_reads.py "$PREVIOUS" --chrome "$CHROME" --all-browsers --output before.json
python -B scripts/check_frame_reads.py "$DASHDOM" --chrome "$CHROME" --all-browsers --output after.json
python -B scripts/check_frame_reads.py --all-browsers --verify before.json after.json
```
