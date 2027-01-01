# Memory with 500 JavaScript tabs

The [new build](https://github.com/DattaDhebe/dashdom/commit/5240077550800b00c08beec5813d85bd8116a20c)
used less memory than [6da3b85](https://github.com/DattaDhebe/dashdom/commit/6da3b85be55c4aa947ea97531650ddb01a743e27)
in both launch orders for all three workloads. **The heaviest 500-tab
workload still exceeded 1 GiB once in two runs.** Both builds completed
both runs at 450 tabs.

![Sampled working sets in MiB. The new build finished five of six 500-tab trials. Three trials across both builds stopped at revisit.](peaks.svg)

## What each page did

- **Basic** pages checked a button handler, cookies, history and web storage.
- **Active** pages also wrote and read a per-session IndexedDB marker,
  formatted a UTC date and cancelled a WebSocket before connecting.
- **Mixed** pages did all of that, then fetched a Blob URL, checked its
  headers, read the stream through end-of-file, read a cloned response,
  selected a DOM range and verified a structured clone of the Blob.

Every visit had to pass its page checks. On revisit, each tab had to
recover its own state. Reopening after close had to start fresh. The
Blob stayed local. The test opened no live socket connections.

## Results on 1 January 2027

These are Windows GNU x64 development builds after v2.1.1 on one shared
machine. The [build hashes](paired.json) distinguish the executables.
Every trial used 25 sessions per process, a 30-second deadline and a
1,024 MiB limit. We ran the earlier build, the new build twice, then
the earlier build. Links lead to every recorded trial in that comparison.

| Workload | Earlier, run 1 | New, run 1 | New, run 2 | Earlier, run 2 |
| --- | ---: | ---: | ---: | ---: |
| Basic · 500 tabs | [876.07](basic-previous-first.json) | [739.55](basic-new-first.json) | [737.28](basic-new-second.json) | [860.76](basic-previous-second.json) |
| Active · 500 tabs | [1,005.56](active-previous-first.json) | [885.02](active-new-first.json) | [889.82](active-new-second.json) | [980.06](active-previous-second.json) |
| Mixed · 500 tabs | [1,169.32 stopped](mixed-previous-first.json) | [997.93](mixed-new-first.json) | [1,038.06 stopped](mixed-new-second.json) | [1,132.68 stopped](mixed-previous-second.json) |
| Mixed · 450 tabs | [1,000.70](mixed450-previous-first.json) | [885.11](mixed450-new-first.json) | [894.48](mixed450-new-second.json) | [1,020.59](mixed450-previous-second.json) |

All values are the largest sum of sampled worker working sets in MiB.
All 16 peaks occurred at revisit. Sampling at startup and after each
phase can miss short spikes and count shared memory more than once.
The 500-tab runs used 20 processes. The 450-tab runs used 18. These
short loopback tests leave sustained capacity on public sites unverified.

The three stopped runs had completed all 500 revisit checks, 2,500 MCP
calls and 1,000 HTTP requests. The memory check stopped them before
close, reopen and release. Both builds shut down cleanly in every trial.
A full run needs 3,000 calls for 500 basic tabs, 4,500 for 500 active or
mixed tabs and 4,050 for 450 mixed tabs. The new build finished the
500-tab mixed run with 26.07 MiB to spare once and exceeded the limit by
14.06 MiB in the other launch order.

## What changed

The core now loads [21 groups of browser APIs](../../ARCHITECTURE.md#javascript-startup)
on first use. A page can use fetch and streams without loading XHR,
workers or EventSource. Reading a node loads only the wrapper it needs.
Each page keeps its own constructors and state. Reading an API for the
first time runs its factory synchronously, so the cost moves to first
use. Inspecting a [lazy property's descriptor](../../SPEC.md#engine-and-compatibility)
can return an accessor where an older build exposed a data property.

The [previous comparison](../active-tabs/) covered basic and active
pages. The mixed fixture exercises all six groups that build could load
on demand. It still skips several of the new groups.

## Ten tabs in a fresh process

Each trial alternated launch order across 30 pairs of fresh processes.
Each process opened ten scripted tabs together. The larger pages added
1,000 divs with a span inside each. Every build completed 7,200 checks
across the four trials. The first two columns of values are median
private memory at open. Savings are medians of paired differences
with 95% bootstrap intervals. A negative value means a higher cost.

| Trial | Earlier (MiB) | New (MiB) | Paired savings (MiB) | Paired time saved (ms) |
| --- | ---: | ---: | ---: | ---: |
| [Standard](standard/report.json) · [raw](standard/opens.jsonl) | 16.42 | 14.00 | 2.39 [1.96, 2.54] | −0.74 [−1.50, −0.27] |
| [Repeat](standard-repeat/report.json) · [raw](standard-repeat/opens.jsonl) | 16.38 | 14.10 | 2.31 [2.14, 2.66] | 1.38 [0.01, 2.53] |
| [Large](dense/report.json) · [raw](dense/opens.jsonl) | 33.17 | 31.31 | 1.81 [1.57, 2.31] | −2.16 [−3.37, −0.49] |
| [Repeat](dense-repeat/report.json) · [raw](dense-repeat/opens.jsonl) | 33.06 | 31.17 | 1.88 [1.66, 2.14] | −1.68 [−3.15, 0.74] |

All four memory intervals favored the new build. Opening time varied.
The two standard trials went in opposite directions. The larger pages
opened more slowly in the first trial and the repeat interval included
zero.

## General automation timing

In a separate [80-round comparison](paired.json), the new build
completed 20 local tasks in a median of **69.01 ms**. The two 95%
bootstrap intervals for the paired ratio of new to earlier time were
0.940–0.983 and 0.872–0.963. Both favored the new build on this host.
The [raw observations](paired.jsonl.gz) include both schedules and
1,600 private memory samples per build from separate passes.

| Build | Median per 20 tasks | P95 | Highest private memory sample |
| --- | ---: | ---: | ---: |
| Earlier | 71.35 ms | 93.58 ms | 8.53 MiB |
| New | 69.01 ms | 78.46 ms | 8.14 MiB |

The 50 ms and 5 MiB targets remain open. Use the paired results for
this comparison. The same executable can run faster or slower on
different days or under different background loads.

## Browser checks

The earlier and new builds passed **48/48** local checks each.
Chrome, Edge and Firefox ran the same fixtures. WebKit also ran the
eight media and frame cases. Chrome and Edge disagreed with Firefox
and DashDOM on `component-html` in both runs. The [component
notes](../web-api/) describe the difference. These checks add no
public-site compatibility credit.

| Suite | Earlier | New | Agreed across all tested browsers |
| --- | ---: | ---: | ---: |
| Components | [8/8](components-before.json) | [8/8](components-after.json) | 7/8 |
| Definitions | [4/4](definition-before.json) | [4/4](definition-after.json) | 4/4 |
| Slot changes | [16/16](slots-before.json) | [16/16](slots-after.json) | 16/16 |
| Declarative shadow roots | [12/12](declarative-before.json) | [12/12](declarative-after.json) | 12/12 |
| Media | [3/3](media-before.json) | [3/3](media-after.json) | 3/3 |
| Frames | [5/5](frame-before.json) | [5/5](frame-after.json) | 5/5 |

The new build passed [987 URL cases](url.json) and the [v1.0
client contract](legacy.json). The [Node and Python Playwright
clients](playwright.json) each passed 116/117 operations. The
`data-code` restriction in `read.all` remains.

The [Windows public-read attempt](mcp-interrupted.json) timed out at
IANA after two completed reads and received **no score**. The opt-in
[Linux job](https://github.com/DattaDhebe/dashdom/actions/runs/53165852886/job/164641519152)
passed 64/64 checks with its own package on a different network.

## Reproduce or replay

Follow the [scale instructions](../../../benchmarks/compat/SCALE.md)
for basic, active and mixed pages. Keep the same mode, tab count, peak
limit and timeout for both executables. Repeat the mixed run with
`--sessions 450`. The normal verifier rejects every stopped run.
The chart verifier checks the exact failure point and cleanup for
each interrupted trial.

```sh
python -B scripts/render_mixed.py --check
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B integrations/cdp/matrix/results.py docs/results/mixed-tabs/playwright.json --require-target
```

For fresh timing runs on Windows, follow the [paired build and startup
commands](../on-demand-apis/#reproduce). For the browser checks use
Python Playwright with Firefox and WebKit, installed Edge and a Chrome
executable. Run these for each DashDOM build using fresh output paths.

```sh
for suite in components slots declarative definition; do
  python -B benchmarks/compat/web_api.py --suite "$suite" --dashdom BINARY --browser chrome --chrome CHROME --browser edge --browser firefox
done
python -B scripts/check_media_fallback.py BINARY --chrome CHROME --all-browsers --output media.json
python -B scripts/check_frame_reads.py BINARY --chrome CHROME --all-browsers --output frame.json
```

The components command reports a nonzero exit when reference browsers
disagree. Inspect its per-case results.
