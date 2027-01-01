# Reading content after timers and frame callbacks

Development build [6b82827](https://github.com/DattaDhebe/dashdom/commit/6b82827bc0b579592fddc7a38a91697c7d395d68)
finished a Vue transition that timed out on
[00e2b0d](https://github.com/DattaDhebe/dashdom/commit/00e2b0de6367e5009040c595ac028ca43925d926).
It also passed all eight checks on four timetable pages. The two
Windows x64 GNU executables report the v2.1.1 package version. Their
file hashes and source revisions identify the development code.

## Vue transition

The [fixture](../../../scripts/check_vue_transition.py) uses the pinned
Vue 3.5.13 production runtime. Vue inserts a paragraph, schedules two
frame callbacks and uses a timer to finish the transition. The page
must observe the active class on entry when enabled, receive one completion,
remove the classes and cancel a stale text update. Only then can it
show **G24 on platform 3**. A control disables CSS transitions on the
same component.

| Page | [00e2b0d](vue-before.json) | [6b82827](vue-after.json) | Chrome 159 |
| --- | --- | --- | --- |
| Transition disabled | Exact in both modes | Exact in both modes | Exact with scripts |
| Transition enabled | Timed out in both modes | Exact in both modes | Exact with scripts |

DashDOM used strict and recovery modes with a static control from
each response. Chrome ran with scripts off and on. None of the static
controls contained the answer. The test checks the DOM lifecycle.
It makes no claim about CSS appearance or display timing.

## Timetable callbacks

A [second fixture](../../../scripts/check_scheduled_callbacks.py) asks
for **G24 at 08:25 on platform 3**. The original page shows “Wait”.
The checks require exact text, a matching control and no extra requests.
Each column below covers two modes per page for four pages.

| Check | [00e2b0d](before.json) | [6b82827](after.json) |
| --- | --- | --- |
| Repeating timer scans three departures | Missing interval | Two exact answers |
| Cancel a frame, share one timestamp and defer a nested callback | Missing frame API | Two exact answers |
| Timer hands the selection to the frame callbacks | Missing interval | Two exact answers |
| Progress hook throws on the second tick | Missing interval | Strict stop and one partial answer |

The **8/8** result includes seven exact answers and one expected strict
failure. In recovery mode the throwing page had to report exactly one
exception and still return the full text. Chrome 159, Edge 159, Firefox
162 and WebKit 27.2 each passed all eight controls with scripts off and
on. Each observed one exception on the scripted throwing page.

The [runtime](../../ARCHITECTURE.md#page-callbacks) groups frame
callbacks after about 16 ms and never draws a frame. The
[crawler tests](../../../src/crawl/tests.rs) also cover cancellation
after dispatch, the shared 32-slot pending limit and the 512-task
lifetime limit. These local fixtures add no public-site credit.

## Regression checks

- The [MCP replay](mcp.json) passed 32 Markdown reads and 32 CSS reads,
  with four attempts per mode on the same eight URLs. It used the v2.1.1
  desktop link and the [original schedule](../mcp-reads/observations.csv).
- The [v1.0.0 client replay](legacy.json) verified 22 tool schemas and
  11 loopback requests. The [Playwright matrix](playwright.json)
  passed 116 of 117 operations in each client. The
  [attribute policy](../../../integrations/cdp/matrix/INPUT-STATE.md)
  still blocks `data-code` in `read.all`.
- All [six platform jobs and packaging](https://github.com/DattaDhebe/dashdom/actions/runs/53091236524)
  passed. The Windows build retained all 987 pinned URL cases. It passed the
  local React and Vue mount and hydration checks. Of 82 isolation and
  policy checks, 75 passed and seven were skipped on this platform.
- The [100-site study](../web-reads/#development-build-6b82827) uses
  fresh public responses and scores partial answers separately.

## Timing and private memory

The [paired comparison](paired.json) used the same two Windows builds.
Each worker completed 80 measured rounds of the standard 20 tasks on
loopback. Startup and the Vue and timetable fixtures are excluded. A
separate run sampled private memory at 1,600 task boundaries per build.

| Build | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| 00e2b0d | 138.06 ms | 374.82 ms | 9.26 MiB |
| 6b82827 | 130.63 ms | 308.58 ms | 9.43 MiB |

The median paired ratios of new to previous elapsed time were 1.016
and 0.983 across two schedules of 40 rounds each. Both 95% bootstrap
intervals included 1 (0.981–1.039 and 0.929–1.039). The
[raw observations](paired.jsonl.gz) show substantial variation on
this shared Windows host. They do not establish a speedup. The highest
sample rose by 0.17 MiB. Sampling can miss short peaks. A separate
endurance trial ran once per minute. Compare these two builds only
within this run. The Windows release packages use MSVC.

## Reproduce

Use Python 3.11 or later. The offline tests read the recorded outcomes,
compare the tested binaries and reconstruct the timing summary.

```sh
python -B scripts/test_scheduled_callbacks.py
python -B scripts/test_vue_transition.py
python -B scripts/test_callback_reports.py
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B integrations/cdp/matrix/results.py docs/results/scheduled-callbacks/playwright.json --require-target
```

Build the executable from the revision you want to test. Supply an
archive directory containing the original `vue-3.5.13.tgz` from npm.
The harness verifies the archive before serving the runtime on loopback.
The [CI workflow](../../../.github/workflows/ci.yml) runs both tests.

```sh
cargo build --release --locked
python -B scripts/check_scheduled_callbacks.py --dashdom target/release/dashdom
python -B scripts/check_vue_transition.py target/release/dashdom /path/to/archives
```

To include local browsers, install Python Playwright and the desired
browsers. Append `--browser chrome --chrome PATH --browser edge --edge PATH --browser firefox --browser webkit`
to the timetable command or `--chrome PATH` to the Vue command. Use
`--output NEW.json` for either report. The old build should fail both
harnesses. Use the scripts from the new revision for both builds.
