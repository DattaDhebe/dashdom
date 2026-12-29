# Engine verification for 5fd2016

[Linux x64 job](https://github.com/DattaDhebe/dashdom/actions/runs/52583230340/job/162705311046) ·
[Source](https://github.com/DattaDhebe/dashdom/commit/5fd2016614fc68da1b371757b56802a16b21cbc5)

These are development measurements. The executable still identifies itself
as 1.0.0. The tested source includes subsequent changes.

## Windows timing and memory

[![Animated comparison of the six browsers used in the source trial.](browser-times.svg)](https://dattadhebe.github.io/dashdom/browsers.html?build=5fd2016)

On Windows 11 x64, all six engines completed 1,600 measured local tasks
each. The [timing report](timing/report.json) covers 80 warm rounds of
20 tasks. DashDOM used MCP. The other engines used Playwright 1.66.1.
Each ratio divides the corresponding median by DashDOM's median.

| Engine | Median per round | P95 | Time relative to DashDOM |
| --- | ---: | ---: | ---: |
| DashDOM 5fd2016 | 142.9 ms | 301.2 ms | 1.0× |
| Playwright WebKit | 1,343.1 ms | 2,255.8 ms | 9.4× |
| Chrome for Testing | 1,603.6 ms | 2,271.0 ms | 11.2× |
| Microsoft Edge | 2,006.3 ms | 2,523.8 ms | 14.0× |
| Brave | 2,087.6 ms | 2,671.4 ms | 14.6× |
| Playwright Firefox | 3,237.7 ms | 5,828.2 ms | 22.7× |

The separate [private memory trial](memory/report.json) sampled each
browser's process tree at task boundaries. The highest sample was
8.4 MiB for DashDOM and 680.3 MiB for Chrome. These observations can
miss transient peaks. DashDOM missed the proposed 75 ms and 7 MiB goals.

The source build used the GNU toolchain. The Windows distribution uses
MSVC. This was a shared development workstation. Absolute timings were
higher than in the [earlier release run](../../BENCHMARKS.md#browser-comparison-on-windows)
across all six engines. The trials do not isolate the impact of the
engine changes. After both timed trials, the loopback server reported
closed connections while waiting for further requests. Replay confirmed
all required requests, outcomes, ordering and timing records.

Replay the [raw timings](timing/raw.jsonl.gz) and [memory samples](memory/samples.jsonl.gz)
from the repository root with Python 3.11 or later.

```sh
python -B scripts/replay_windows_build.py docs/results/engine-5fd2016
```

## Correctness

| Check | Evidence |
| --- | --- |
| Pinned URL constructor corpus | [987 passed, zero skipped and zero regressions](urls.json) |
| Scripted local actions | [57/57 on Linux x64](local-actions.json) |
| Concurrent sessions | [10 pending requests at once and 60/60 state checks on Linux](sessions.json) |
| Windows x64 GNU build | [10 pending requests and 60/60 checks](sessions-windows.json) |
| Public page reads | [16 clean matches and 32 partial matches across 100 sites](../web-reads/) |

The first three reports come from the Linux job. Windows session tests
used an optimized local build of the same source. Each session test
covered a single browser process, 30 loopback HTTP requests and clean
shutdown. This checks independent state over a short interval. It cannot
establish sustained throughput, process isolation or long-term stability.

The [separate Windows action comparison](../interactions/windows-57.json)
used a development debug build before the final crawler changes, Chrome
159.0.8154.112, Edge 159.0.4402.78 and Playwright Firefox 162.0.1.
Each engine passed all 57 tasks. The case and suite hashes match the
Linux run. The reports record their own executable hashes.

[Reproduce the action checks](../../../benchmarks/compat/INTERACTIONS.md) ·
[Run the session test](../../../benchmarks/compat/SESSIONS.md)
