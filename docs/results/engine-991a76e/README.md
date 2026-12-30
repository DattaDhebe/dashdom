# DashDOM engine checks for 991a76e

[Engine source](https://github.com/DattaDhebe/dashdom/commit/991a76e427c31973e99047b7bcb416eef76d160c) · [Previous build](../engine-5c0e7ed/) · [Test procedure](../../../benchmarks/compat/SOAK.md)

The optimized Windows x64 GNU executable includes the reviewed button
implementation. This development build still reports version 1.4.0.
The Windows release package uses MSVC. Compare the executable digest in
each report before combining results.

## Windows timing and memory

![Measured time for 20 tasks with DashDOM and five other browsers](browser-times.svg)

All six browsers completed **1,600 measured tasks each**. On a shared
Windows 11 workstation we ran two trials of 40 scored rounds. Each round
covered the same 20 local tasks. DashDOM used MCP and the other browsers
used Playwright 1.66.1. Startup and warm-up are excluded.
Ratios compare the median round time to DashDOM before rounding.

| Engine | Median | P95 | Time relative to DashDOM |
| --- | ---: | ---: | ---: |
| DashDOM | 172.2 ms | 363.8 ms | 1.0× |
| Playwright WebKit | 1,655.1 ms | 5,697.7 ms | 9.6× |
| Chrome for Testing | 1,923.1 ms | 2,796.0 ms | 11.2× |
| Microsoft Edge | 2,205.5 ms | 3,168.7 ms | 12.8× |
| Brave | 2,226.9 ms | 3,435.5 ms | 12.9× |
| Playwright Firefox | 4,205.3 ms | 11,854.1 ms | 24.4× |

In a [separate memory run](memory/report.json), the highest sampled
private memory across each process tree was **7.1 MiB** for DashDOM
and **642.0 MiB** for Chrome. Task-end sampling can miss brief peaks.
Two background endurance trials ran at one-minute intervals and other
work shared the machine. Compare engines within this run. Different
workstation loads prevent attributing cross-run changes to the code alone.

The Firefox ratio reached the 20× target in this trial. Its 95th
percentile exceeded 11 seconds per round. The server logged connection
resets during browser shutdown. The [offline replay](#offline-verification)
confirmed every expected request and answer. The 60 ms, 6 MiB, 15× Chrome
and 18× Edge targets remain open.

[Timing report](timing/report.json) · [Timing records](timing/raw.jsonl.gz) ·
[Memory records](memory/samples.jsonl.gz) · [Method](../../BENCHMARKS.md)

## Concurrent sessions and connections

The [single-process test](sessions-windows.json) opened ten simultaneous
sessions and verified all 30 requests. The [four-process test](overlap-windows.json)
held all initial responses until 100 distinct requests arrived. Each
process handled 25 tabs. All 1,000 sessions across ten rounds passed.
That covers 3,000 requests and 6,000 checks in 6.44 seconds on a shared
Windows workstation.

| Measurement | Result |
| --- | ---: |
| Median session completion | 610 ms |
| 95th percentile | 730 ms |
| 99th percentile | 736 ms |
| Highest sampled combined working set | 140.7 MiB |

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
python -B scripts/replay_windows_build.py docs/results/engine-991a76e
python -B scripts/check_crawl_reports.py docs/results/engine-991a76e --concurrency
```
