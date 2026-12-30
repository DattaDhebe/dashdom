# DashDOM engine checks for 113c270

[Engine source](https://github.com/DattaDhebe/dashdom/commit/113c27099fa88c48f61406cca6704855edbd98da) · [Previous build](../engine-9831804/) · [Test procedure](../../../benchmarks/compat/SOAK.md)

This optimized Windows x64 GNU development build includes the
[optional inspection fields](../../../integrations/devtools/) and still reports version 1.4.0.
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
| DashDOM | 123.2 ms | 179.5 ms | 1.0× |
| Playwright WebKit | 1,080.4 ms | 1,477.9 ms | 8.8× |
| Chrome for Testing | 1,199.1 ms | 1,567.3 ms | 9.7× |
| Brave | 1,471.5 ms | 1,933.1 ms | 11.9× |
| Microsoft Edge | 1,631.3 ms | 1,962.5 ms | 13.2× |
| Playwright Firefox | 2,010.6 ms | 3,235.3 ms | 16.3× |

In a [separate memory run](memory/report.json), the highest sampled
private memory across each process tree was **8.1 MiB** for DashDOM
and **660.5 MiB** for Chrome. Task-end sampling can miss brief peaks.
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
That covers 3,000 requests and 6,000 checks in 9.44 seconds on a shared
Windows workstation.

| Measurement | Result |
| --- | ---: |
| Median session completion | 824 ms |
| 95th percentile | 1,518 ms |
| 99th percentile | 1,530 ms |
| Highest sampled combined working set | 168.9 MiB |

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
python -B scripts/replay_windows_build.py docs/results/engine-113c270
python -B scripts/check_crawl_reports.py docs/results/engine-113c270 --concurrency
```
