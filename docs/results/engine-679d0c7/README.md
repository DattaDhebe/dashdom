# DashDOM engine checks for 679d0c7

[Engine source](https://github.com/DattaDhebe/dashdom/commit/679d0c7a1917c9407f08e93baded2a142c4057ae) · [Previous build](../engine-991a76e/) · [Test procedure](../../../benchmarks/compat/SOAK.md)

This optimized Windows x64 GNU development build includes the
[web API changes](../web-api/) and still reports version 1.4.0.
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
| DashDOM | 232.5 ms | 491.4 ms | 1.0× |
| Chrome for Testing | 2,078.6 ms | 3,009.3 ms | 8.9× |
| Playwright WebKit | 2,223.5 ms | 4,879.0 ms | 9.6× |
| Microsoft Edge | 2,365.9 ms | 2,791.4 ms | 10.2× |
| Brave | 2,555.0 ms | 3,385.7 ms | 11.0× |
| Playwright Firefox | 6,372.6 ms | 13,659.6 ms | 27.4× |

In a [separate memory run](memory/report.json), the highest sampled
private memory across each process tree was **8.3 MiB** for DashDOM
and **605.8 MiB** for Chrome. Task-end sampling can miss brief peaks.
Two background endurance trials ran at one-minute intervals and other
work shared the machine. Compare engines within this run. Different
workstation loads prevent attributing cross-run changes to the code alone.

The server logged connection resets during browser shutdown. The
[offline replay](#offline-verification) verified every expected request and answer.

[Timing report](timing/report.json) · [Timing records](timing/raw.jsonl.gz) ·
[Memory records](memory/samples.jsonl.gz) · [Method](../../BENCHMARKS.md)

## Concurrent sessions and connections

The [single-process test](sessions-windows.json) opened ten simultaneous
sessions and verified all 30 requests. The [four-process test](overlap-windows.json)
held all initial responses until 100 distinct requests arrived. Each
process handled 25 tabs. All 1,000 sessions across ten rounds passed.
That covers 3,000 requests and 6,000 checks in 7.43 seconds on a shared
Windows workstation.

| Measurement | Result |
| --- | ---: |
| Median session completion | 636 ms |
| 95th percentile | 1,357 ms |
| 99th percentile | 1,363 ms |
| Highest sampled combined working set | 168.8 MiB |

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
python -B scripts/replay_windows_build.py docs/results/engine-679d0c7
python -B scripts/check_crawl_reports.py docs/results/engine-679d0c7 --concurrency
```
