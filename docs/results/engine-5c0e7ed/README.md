# DashDOM engine checks for 5c0e7ed

[Engine source](https://github.com/DattaDhebe/dashdom/commit/5c0e7edd808d276c35dac88defdffbc11353eee7) · [Previous development build](../engine-1638528/) · [Static CLI measurements](../cli-5c0e7ed/)

This v1.5 development build reports version 1.4.0. The Windows tests
used the same optimized GNU executable throughout. The Windows release
package uses MSVC. The executable digests identify each tested build.

## Windows timing and memory

![Median time for 20 tasks with Chrome, Edge, Brave, Firefox and WebKit compared to DashDOM](browser-times.svg)

Each browser answered all **1,600 measured tasks** correctly. The
[timing report](timing/report.json) covers two trials of 40 rounds after
warmup on one shared Windows 11 workstation. Each round contained 20
local tasks. DashDOM used MCP. Playwright 1.66.1 drove the other browsers.
Ratios divide each median by DashDOM's median before rounding.

| Engine | Median | P95 | Time relative to DashDOM |
| --- | ---: | ---: | ---: |
| DashDOM | 141.5 ms | 364.7 ms | 1.0× |
| Playwright WebKit | 1,155.2 ms | 2,662.9 ms | 8.2× |
| Chrome for Testing | 1,587.2 ms | 2,654.8 ms | 11.2× |
| Brave | 1,815.2 ms | 2,882.0 ms | 12.8× |
| Microsoft Edge | 1,906.1 ms | 2,337.4 ms | 13.5× |
| Playwright Firefox | 2,412.2 ms | 3,649.2 ms | 17.0× |

The [separate memory trial](memory/report.json) sampled private bytes
across each process tree after tasks. The highest observations were
**7.9 MiB** for DashDOM and **673.7 MiB** for Chrome. Short peaks between
samples may be larger.

This run missed the proposed 60 ms and 6 MiB targets and the 15× Chrome,
18× Edge and 20× Firefox targets. Another endurance trial ran at one-minute
intervals while the workstation handled other work. The server reported
connection resets during browser shutdown. Offline replay verified the
answers, order and required requests. Differences between studies on this
shared machine cannot isolate the effect of a single engine change.

[Timing samples](timing/raw.jsonl.gz) · [Memory samples](memory/samples.jsonl.gz) · [Method](../../BENCHMARKS.md)

## Concurrent sessions and connections

The [ten-session trial](sessions-windows.json) verified 60 state checks
in one process. A [second trial](overlap-windows.json) held back responses
until all 100 requests arrived across four processes. All 1,000 session
samples passed over ten rounds in 5.04 seconds, with 3,000 requests and
6,000 checks. The highest combined working set observed was 141.9 MiB.
This measure includes shared pages and differs from private memory.
The trial establishes short-term overlap only. A full day needs its own
[verified report](../../../benchmarks/compat/SOAK.md).

The [HTTP/1.1 trial](connections-windows.json) completed 15 GETs over
six connections. Two stayed idle after four parallel requests. All six
closed before process shutdown.

## Endurance

The [first 24-hour attempt](endurance-failed-windows.json) on shared Windows
hardware **failed** after 6 h 52 min 5 s. Four persistent processes opened
100 sessions once a minute. All 41,200 sessions in rounds 1–412 passed.
Round 413 reached the fixture with all 100 opens and 100 revisits.
Two revisit replies failed on the third worker (slots 54 and 58). The other
98 sessions were incomplete when the driver stopped. The workers exited cleanly.

The highest combined working set sampled was 198.4 MiB against a 512 MiB
budget. This run recorded 123,800 HTTP requests. The original driver
grouped JSON-RPC and tool errors together, so the report cannot identify
the cause. Later [driver versions](../../../benchmarks/compat/SOAK.md)
retain fixed diagnostic categories. A new trial must complete the entire
duration independently.

## Linux x64

The [CI job](https://github.com/DattaDhebe/dashdom/actions/runs/52634121567/job/162879527736)
at [77c5626](https://github.com/DattaDhebe/dashdom/commit/77c5626aef8309ccc4f42717612e6595df666cd6)
used the same engine sources and Cargo lockfile. It passed
[987 URL cases](urls.json) and [57 local scripted workflows](local-actions.json).
The [Python and Node.js Playwright clients](playwright-linux.json)
passed 116 of 117 paired operations. The protected attribute read remains
restricted. These are local checks. The public website goal remains open.

[Session checks](sessions.json) · [Connection reuse](connections-linux.json) ·
[Five launches through MCP discovery](startup-linux.json)

## Offline replay

Use Python 3.11 or later from the repository root.

```sh
python -B scripts/replay_windows_build.py docs/results/engine-5c0e7ed
python -B scripts/check_crawl_reports.py docs/results/engine-5c0e7ed --concurrency
```
