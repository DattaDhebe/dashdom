# Reading a station announcement when media cannot play

Some pages provide an alternative only when they know that a clip
cannot play. On 1 January 2027, DashDOM read **G24 now leaves from
platform 7** through all three paths. The previous build returned that
answer only on the text control.

| Browser | Text control | Unsupported audio type | Rejected video request |
| --- | --- | --- | --- |
| [DashDOM 5a448ef](https://github.com/DattaDhebe/dashdom/commit/5a448ef8d3e963e779048268d963cb2e093cd7a8) | Pass | Fail | Fail |
| [DashDOM a43c3b1](https://github.com/DattaDhebe/dashdom/commit/a43c3b18eef8074ea3bb33d2d51e9e151d93f2bd) | Pass | Pass | Pass |
| Chrome 159.0.8154.112 | Pass | Pass | Pass |
| Edge 159.0.4402.78 | Pass | Pass | Pass |
| Playwright Firefox 162.0.1 | Pass | Pass | Pass |
| Playwright WebKit 27.2 | Pass | Pass | Pass |

The [before](before.json) and [after](after.json) reports cover
identical pages, expected answers and browser versions. Each
[local test](../../../scripts/check_media_fallback.py) first requires
`Wait` with scripts disabled. With scripts enabled the page must
display the complete announcement. Each task requires exactly two
page requests. The fixtures contain no playable audio or video.

1. **Text control** builds the announcement directly.
2. **Format check** shows the text only if `canPlayType()` returns an
   empty string for an unsupported audio type.
3. **Playback rejection** shows the text only if `play()` returns a promise
   that rejects with a `NotAllowedError` or `NotSupportedError` DOMException.
   Throwing synchronously, hanging or signaling success fails the test.

DashDOM [denies playback](../../SPEC.md#media-fallback-text) with
`NotAllowedError`. Reference browsers can reject the unsupported type
for a different reason. The table compares the text visible to an agent.
A separate [MCP test](../../../tests/mcp_stdio/media_policy.rs) checks
the exact rejection, clicks a button and records the page requesting
a transcript. Only the page and transcript arrive at the server.
Neither audio nor video is downloaded or played.

During fixture development, WebKit requested internal blob URLs for
an HTML video element with scripts disabled. The final fixture creates
that element in script so the control is identical on every engine.
Both published runs use this version and the original request rule.
These local comparisons contribute no credit to the [100-site study](../web-reads/).

## Regression checks

- [64/64 public reads](mcp.json) passed. The schedule covers 32 Markdown
  checks and 32 CSS checks over four rounds on eight URLs. Five URLs
  belong to DashDOM's documentation.
- [Legacy clients](legacy.json) passed 22 schema checks and 11 loopback
  requests. [Python and Node.js Playwright](playwright.json) passed 116
  of 117 operations in both clients. The [attribute policy](../../../integrations/cdp/matrix/INPUT-STATE.md)
  withholds `data-code` on `read.all`.
- The optimized Windows build also passed all 987 URL cases, the
  React, Vue, Angular and Lit checks, the frame and binary reads,
  and 2,688 UTC formatting comparisons across 28 locales. On Windows, 75 policy
  checks passed and seven were skipped.
- [500 scripted tabs](script-500.json) shared 20 processes. All 3,000
  tool calls and 1,500 requests completed. The highest of seven
  combined working set samples was 949.6 MiB, below the 1,024 MiB
  limit. The sum can count shared pages more than once. All workers
  exited cleanly.

## Timing and memory

The [paired trial](paired.json) compared two optimized Windows x64 GNU
development builds on a shared machine running a separate endurance
check every minute. Both report version 2.1.1. The hashes in the
[raw samples](paired.jsonl.gz) distinguish the binaries. In each run, both builds ran the
standard 20 local tasks 80 times, excluding startup. A separate memory
pass recorded 1,600 samples per build at task boundaries. Short peaks
can fall between samples.

| Source | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| First · 5a448ef | 143.16 ms | 336.45 ms | 8.84 MiB |
| First · a43c3b1 | 154.36 ms | 327.24 ms | 9.13 MiB |
| Repeat · 5a448ef | 101.78 ms | 154.48 ms | 9.09 MiB |
| Repeat · a43c3b1 | 101.71 ms | 162.02 ms | 10.25 MiB |

The higher median on the first run prompted one [repeat](repeat.json)
with the same binaries and schedule. The [repeat samples](repeat.jsonl.gz)
are available alongside the initial samples. Here are the median ratios
of new to previous elapsed time across the two sets of 40 matched pairs
in each run. A value above 1 means the new build took longer.

| Run | First 40 pairs (95% bootstrap interval) | Second 40 pairs (95% bootstrap interval) |
| --- | ---: | ---: |
| First | 1.029 (0.960–1.089) | 1.036 (1.003–1.104) |
| Repeat | 0.997 (0.970–1.027) | 1.013 (0.948–1.046) |

One interval showed a slowdown. Both repeat intervals included 1, so
the slowdown did not reproduce consistently. The new build's highest
private memory sample was higher in both runs. These measurements
leave the speed and memory goals open.

## Reproduce

To verify the reports offline, use Python 3.11 or later.

```sh
python -B scripts/test_media_fallback.py
python -B scripts/check_media_fallback.py --all-browsers --verify docs/results/media-fallback/before.json docs/results/media-fallback/after.json
python -B benchmarks/compat/scale.py --sha256 3b2709d5ae4037687d582e1d0c534f1476c6de3aa79ff9fd03611db0ce408c1c --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/media-fallback/script-500.json
python -B integrations/cdp/matrix/results.py docs/results/media-fallback/playwright.json --require-target
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
```

To repeat the comparison, build the two linked revisions separately.
Point `PREVIOUS`, `DASHDOM` and `CHROME` to the executables. Install
Python Playwright with Firefox and WebKit, plus local Edge. Use the
same browsers for both trials and new output paths. Run the first
command separately. It saves the failures and exits nonzero.

```sh
python -B scripts/check_media_fallback.py "$PREVIOUS" --chrome "$CHROME" --all-browsers --output before.json
python -B scripts/check_media_fallback.py "$DASHDOM" --chrome "$CHROME" --all-browsers --output after.json
python -B scripts/check_media_fallback.py --all-browsers --verify before.json after.json
```
