# DashDOM engine checks for 9f45728

[Engine source](https://github.com/DattaDhebe/dashdom/commit/9f457288e9df55b42aae26f3395a406f53589b24) · [Previous build](../engine-113c270/) · [Test procedure](../../../benchmarks/compat/SOAK.md)

This optimized Windows x64 GNU build tests the [stability branch](../../MIGRATION.md)
before the queued button fix. It reports version 1.4.0. The exact Git revision
and executable digest identify this run.
Windows release archives use MSVC. The checks below use the same
executable digest throughout.

## Windows timing and memory

![Measured time for 20 tasks with DashDOM and five other browsers](browser-times.svg)

All six browsers completed **1,600 measured tasks each**. On a shared
Windows 11 workstation we ran two trials of 40 scored rounds. Each round
covered the same 20 local tasks. DashDOM used MCP and the other browsers
used Playwright 1.66.1. Startup and warm-up are excluded.
Ratios compare the median round time to DashDOM before rounding.

| Engine | Median | P95 | Time relative to DashDOM |
| --- | ---: | ---: | ---: |
| DashDOM | 154.8 ms | 269.1 ms | 1.0× |
| Playwright WebKit | 1,304.8 ms | 1,902.0 ms | 8.4× |
| Chrome for Testing | 1,446.9 ms | 1,880.1 ms | 9.3× |
| Brave | 1,864.4 ms | 2,336.2 ms | 12.0× |
| Microsoft Edge | 1,961.2 ms | 2,368.4 ms | 12.7× |
| Playwright Firefox | 2,841.2 ms | 5,964.8 ms | 18.4× |

In a [separate memory run](memory/report.json), the highest sampled
private memory across each process tree was **7.9 MiB** for DashDOM
and **746.4 MiB** for Chrome. Task-end sampling can miss brief peaks.
Two background endurance trials ran at one-minute intervals and other
work shared the machine. Compare engines within this run. Different
workstation loads prevent attributing cross-run changes to the code alone.

The server reported connection resets during shutdown. The [offline replay](#offline-verification) verified every expected request and answer.

[Timing report](timing/report.json) · [Timing records](timing/raw.jsonl.gz) ·
[Memory records](memory/samples.jsonl.gz) · [Method](../../BENCHMARKS.md)

## Concurrent sessions and connections

The [single-process test](sessions-windows.json) opened ten simultaneous
sessions and verified all 30 requests. The [four-process test](overlap-windows.json)
held all initial responses until 100 distinct requests arrived. Each
process handled 25 tabs. All 1,000 sessions across ten rounds passed.
That covers 3,000 requests and 6,000 checks in 8.39 seconds on a shared
Windows workstation.

| Measurement | Result |
| --- | ---: |
| Median session completion | 801 ms |
| 95th percentile | 1,115 ms |
| 99th percentile | 1,117 ms |
| Highest sampled combined working set | 182.6 MiB |

Completion time starts when the round begins and ends on the final
release reply. It includes waiting for peers. Working sets can count
shared memory multiple times. The 21 samples cover startup, all opens
and all releases. The 512 MiB budget applies to the sum across the pool.

The [connection test](connections-windows.json) used six HTTP/1.1
connections for 15 requests. Two stayed idle after four parallel fetches.
The server observed all six close before worker shutdown.

This short test cannot establish 24-hour operation. The
[first endurance attempt on 5c0e7ed](../engine-5c0e7ed/#endurance)
stopped during round 413. Its partial results remain separate.

## Offline verification

Run these commands from the repository root with Python 3.11 or later.

```sh
python -B scripts/replay_windows_build.py docs/results/engine-9f45728
python -B scripts/check_crawl_reports.py docs/results/engine-9f45728 --concurrency
```
