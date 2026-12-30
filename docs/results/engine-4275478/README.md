# DashDOM engine checks for 4275478

[Engine source](https://github.com/DattaDhebe/dashdom/commit/4275478e0e34a957a61e8b5d67a86417e7a2756a) · [Previous build](../engine-8fd8e8d/) · [Test procedure](../../../benchmarks/compat/SOAK.md)

This optimized Windows x64 GNU development build includes the
[static reader](../../RUST.md) and still reports version 1.6.0.
Windows release archives use MSVC. The checks below use the same
executable digest throughout.

The [legacy client check](legacy-clients.json) ran the v1.0.0 contract
and Python and Node clients against this executable. All 22 tool schemas
and 11 client requests passed. See [how to repeat it](../../STABILITY.md#replay-the-v100-clients).

## Windows timing and memory

![Measured time for 20 tasks with DashDOM and five other browsers](browser-times.svg)

All six browsers completed **1,600 measured tasks each**. On a shared
Windows 11 workstation we ran two trials of 40 scored rounds. Each round
covered the same 20 local tasks. DashDOM used MCP and the other browsers
used Playwright 1.66.1. Startup and warm-up are excluded.
Ratios compare the median round time to DashDOM before rounding.

| Engine | Median | P95 | Time relative to DashDOM |
| --- | ---: | ---: | ---: |
| DashDOM | 107.0 ms | 164.7 ms | 1.0× |
| Playwright WebKit | 948.7 ms | 1,329.4 ms | 8.9× |
| Chrome for Testing | 1,102.6 ms | 1,630.5 ms | 10.3× |
| Brave | 1,282.8 ms | 1,897.3 ms | 12.0× |
| Microsoft Edge | 1,449.2 ms | 2,039.7 ms | 13.5× |
| Playwright Firefox | 1,739.0 ms | 3,285.2 ms | 16.2× |

In a [separate memory run](memory/report.json), the highest sampled
private memory across each process tree was **8.0 MiB** for DashDOM
and **643.1 MiB** for Chrome. Task-end sampling can miss brief peaks.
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
That covers 3,000 requests and 6,000 checks in 4.36 seconds on a shared
Windows workstation.

| Measurement | Result |
| --- | ---: |
| Median session completion | 372 ms |
| 95th percentile | 616 ms |
| 99th percentile | 620 ms |
| Highest sampled combined working set | 186.9 MiB |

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
python -B scripts/replay_windows_build.py docs/results/engine-4275478
python -B scripts/check_crawl_reports.py docs/results/engine-4275478 --concurrency
```
