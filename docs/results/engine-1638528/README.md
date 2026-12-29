# DashDOM engine checks for 1638528

[Source](https://github.com/DattaDhebe/dashdom/commit/1638528941de2e101a2ecbb27db304dc50ff9514) · [CI run](https://github.com/DattaDhebe/dashdom/actions/runs/52617077078)

This v1.4 development build still reports version 1.3.0. The source commit
and executable digests distinguish it from the published binaries. The
path prefix option, redirect depth fix and JSON precision check came later.
The [Linux x64 job](https://github.com/DattaDhebe/dashdom/actions/runs/52617077078/job/162821757254)
passed [987 URL cases](urls.json), [57 scripted workflows](local-actions.json)
and [60 checks in ten concurrent sessions](sessions.json). Both
[Playwright clients](playwright-linux.json) passed 116 of 117 operations.
Reading a protected attribute remains restricted. The [startup check](startup-linux.json)
measured five launches through MCP tool discovery on the same runner.

## Recovering a crawl

The [export test](../../../scripts/check_crawl_exports.py) interrupts a
process after two completed pages and an in-flight request. The resumed
process reads robots.txt again, checks the output already on disk and
requests the unfinished page. The server counted no repeat GETs for
completed pages. All six exports matched the uninterrupted files byte
for byte.

| Mode | Committed pages | Rows already written | JSONL | CSV | Markdown |
| --- | ---: | ---: | --- | --- | --- |
| [Full](exports-full.json) | 2 | 2 | Identical | Identical | Identical |
| [Changed only](exports-incremental.json) | 2 | 1 | Identical | Identical | Identical |

The second test changes a price in JSON-LD without changing the visible
text. The comparison keeps the updated record, skips an unchanged one
and carries forward the earlier duplicate check. The page count and
exported row count can differ.

## Matching browser observations

The [local fixture](../../../scripts/check_crawl_reference.py) compares
the eight pages reached, link depth and headings before and after a
script changed the document. Chrome for Testing 159.0.8154.112,
Microsoft Edge 159.0.4402.78 and Playwright Firefox 162.0.1
[returned the same observations](crawl-windows.json) as DashDOM. The
[Linux run](crawl-linux.json) matched the same fixed expectations.
The harness applied the crawl order and robots policy to each reference
browser's DOM. One page was denied. The check required an exact query
on a live request but omitted it from the public report.

## Concurrent sessions and connections

A [ten-round Windows check](overlap-windows.json) reached 100 simultaneous
sessions across four workers. The server held each initial request until
all 100 had arrived. All 1,000 session samples passed, with 6,000 checks
and 3,000 requests in 33.42 seconds. The largest combined working set
sample was 173.1 MiB. An unrelated build ran on the same workstation.
The [driver](../../../benchmarks/compat/SOAK.md) measured a short trial
and cannot establish 24-hour stability. The concurrent working set uses
a different metric from the private memory comparison below.

A [separate HTTP/1.1 trial](connections-windows.json) sent 15 GETs over
6 connections, including 4 simultaneous fetches. After the burst,
2 connections stayed idle in that session. The server observed
closure of all 6 sockets before worker shutdown.
Run this check with the [local connection driver](../../../benchmarks/compat/CONNECTIONS.md).

Verify the saved observations from the repository root.

    python -B scripts/check_crawl_reports.py docs/results/engine-1638528

## Platform restrictions

The [native job links and test names](isolation.json) cover CPU expiry,
site boundaries and session disposal on Linux, Windows and macOS for
x64 and ARM64. Each platform also ran its own worker tests. See the
[worker policy](../../../integrations/isolation/) for the limits on
each OS. The [independent assessment](../../../integrations/isolation/REVIEW.md)
remains pending.

## Windows timing and memory

In two trials on a shared Windows 11 workstation, each browser completed
1,600 scored tasks correctly. The [timing report](timing/report.json)
contains 80 measured rounds of 20 tasks each after warmup. DashDOM used
MCP. Playwright 1.66.1 drove the other browsers. Each ratio divides the
corresponding median by DashDOM's median before rounding.

| Engine | Median | P95 | Time relative to DashDOM |
| --- | ---: | ---: | ---: |
| DashDOM | 190.5 ms | 415.4 ms | 1.0× |
| Playwright WebKit | 1,849.5 ms | 3,473.7 ms | 9.7× |
| Chrome for Testing | 1,956.3 ms | 2,972.9 ms | 10.3× |
| Microsoft Edge | 2,346.1 ms | 2,865.7 ms | 12.3× |
| Brave | 2,404.6 ms | 3,211.6 ms | 12.6× |
| Playwright Firefox | 4,519.7 ms | 7,736.3 ms | 23.7× |

The [separate memory run](memory/report.json) sampled each browser's
process tree after tasks. DashDOM's highest observed private memory
was 7.7 MiB and Chrome's was 634.3 MiB. Sampling can miss brief peaks.
These results describe one shared machine and the optimized Windows GNU
build of this commit. The Windows release ZIP uses the MSVC toolchain.

The [concurrent session check](sessions-windows.json) verified 60 state
checks with ten requests pending at the same time. The timing, memory
and session reports identify the same executable by SHA-256. The local
server reported connection resets during browser shutdown. Replay checked
the required requests and results for each completed task. A separate
session endurance test ran on the same workstation at one-minute intervals.
Compilation also overlapped the end of the memory run.
System load varied, so results from different builds cannot isolate
the effect of a code change.

[Replay the animation](https://dattadhebe.github.io/dashdom/browsers.html?build=1638528) ·
[Raw timing records](timing/raw.jsonl.gz) · [Memory samples](memory/samples.jsonl.gz) ·
[Previous run](../engine-20b7a85/)

Use Python 3.11 or later from the repository root to verify the original
samples, reports and chart.

    python -B scripts/replay_windows_build.py docs/results/engine-1638528
