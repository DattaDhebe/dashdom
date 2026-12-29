# DashDOM engine checks for cf23c3d

[Source](https://github.com/DattaDhebe/dashdom/commit/cf23c3daa24fb5ea85f5982e30350a808d289cea) ·
[Linux x64 job](https://github.com/DattaDhebe/dashdom/actions/runs/52596251041/job/162750230310)

This is a v1.2.0 development build. The executable identified itself as
1.1.0 before the version bump. Use the source commit and executable hash
in each report to distinguish it from the v1.1.0 release.

## Correctness

| Check | Evidence |
| --- | --- |
| JavaScript URL constructor | [987 passes, zero skips, zero regressions](urls.json) |
| Scripted actions | [57 passes across 57 local tasks](local-actions.json) |
| Concurrent sessions | [10 pending at once and 60/60 checks in one process](sessions.json) |
| Playwright 1.66.1 | [115/117 in both clients on Linux](playwright-linux.json) and [the same result on Windows](../playwright/dashdom-cf23c3d.json) |

The [Windows reference run](../playwright/chromium-cf23c3d.json) used Chrome for Testing.
The API suite exercises controlled local pages. For live website observations
see the [100-site read study](../web-reads/).

## Windows timing and memory

In two trials on a shared Windows 11 workstation, each browser completed
1,600 scored tasks correctly. The [timing report](timing/report.json)
contains 80 measured rounds of 20 tasks each after warmup. DashDOM used
MCP. Playwright 1.66.1 drove the other browsers. Each ratio divides the
corresponding median by DashDOM's median before rounding.

| Engine | Median | P95 | Time relative to DashDOM |
| --- | ---: | ---: | ---: |
| DashDOM | 163.4 ms | 413.5 ms | 1.0× |
| Playwright WebKit | 1,509.5 ms | 3,236.6 ms | 9.2× |
| Chrome for Testing | 1,664.2 ms | 2,249.6 ms | 10.2× |
| Brave | 2,107.0 ms | 3,072.0 ms | 12.9× |
| Microsoft Edge | 2,124.4 ms | 2,525.8 ms | 13.0× |
| Playwright Firefox | 4,236.2 ms | 9,890.4 ms | 25.9× |

The [separate memory run](memory/report.json) sampled each browser's
process tree after tasks. DashDOM's highest observed private memory
was 7.8 MiB and Chrome's was 634.9 MiB. Sampling can miss brief peaks.
These results describe one shared machine and the optimized Windows GNU
build of this commit. The Windows release ZIP uses the MSVC toolchain.

The [concurrent session check](sessions-windows.json) verified 60 state
checks with ten requests pending at the same time. The timing, memory
and session reports identify the same executable by SHA-256. The local
server reported connection resets during browser shutdown. Replay checked
the required requests and results for each completed task.

[Replay the animation](https://dattadhebe.github.io/dashdom/browsers.html?build=cf23c3d) ·
[Raw timing records](timing/raw.jsonl.gz) · [Memory samples](memory/samples.jsonl.gz) ·
[Previous run](../engine-5fd2016/)

Use Python 3.11 or later from the repository root to verify the original
samples, reports and chart.

    python -B scripts/replay_windows_build.py docs/results/engine-cf23c3d
