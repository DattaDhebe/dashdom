# Scripted read on Linux x64

On 1 January 2027 all three engines returned the expected station name
on **30/30 reads each** in the same QEMU guest. These were 30 variations
of one local task. Each response starts with `Loading` in `#result`. An
inline script selects a station by index. An independent answer list and
the server's request log check the result. No external network interface
was present. This does not measure a public page or the 20-task workload.

![Correct reads for the three local engines](correct.svg)

| Engine | Cold median | Cold p95 | Warm median | Warm p95 | Peak sampled tree RSS |
| --- | ---: | ---: | ---: | ---: | ---: |
| DashDOM v2.1.1 | 38.55 ms | 56.22 ms | 7.78 ms | 11.49 ms | 15.04 MiB |
| Lightpanda 1.0.11 | 26.63 ms | 36.10 ms | 11.18 ms | 16.58 ms | 24.05 MiB |
| Chromium headless shell 156.0.8078.79 | 436.31 ms | 572.01 ms | 45.79 ms | 67.15 ms | 495.59 MiB |

[Full table with throughput, calls and response bytes](table.md) ·
[Schedule, versions and summaries](report.json) · [First attempts](raw.jsonl) ·
[Earlier two-engine run](../protocol/)

## What the numbers mean

Six launches per engine, one cold read per launch and four more on that
worker. Launch order rotates across the six blocks. Concurrency is one.
The cold clock starts before process creation and includes the handshake
and first result. Warm time covers each subsequent task. Shutdown and
idle gaps are excluded. Throughput divides correct tasks by active wall
time. Nearest-rank p95 is the slowest of the six cold samples. A miss,
timeout or dirty exit suppresses performance for the affected engine.

DashDOM used two MCP calls per read, navigation and CSS extraction.
Lightpanda used one MCP evaluate call. Chromium used CDP navigation and
an expression over its DOM. Protocol traffic includes received task
messages through the final answer, including delimiters. Discovery
and handshake bytes are separate. A CDP message is not an MCP call.
CSS layout, WebDriver and screenshots are outside this comparison.

Linux 6.12.117, glibc 2.41, Python 3.13.5, QEMU WHPX on Windows x64,
two virtual CPUs, 3 GiB of guest RAM and a 2 GiB cgroup. Sampling
sums process and descendant RSS with a 5 ms delay between scans.
Shared mappings may count more than once and short peaks can be lost.
This is a timing smoke check on a shared host, with no inference about
dedicated hardware, token costs or general speed.

## Rerun

From a checkout, run unprivileged on an isolated Linux x64 host with
loopback enabled. Use the [Linux release](../../v2.1.1/packages.json),
[Lightpanda 1.0.11](https://github.com/lightpanda-io/browser/releases/tag/1.0.11)
and the Debian 156.0.8078.79-1~deb13u1 chromium-headless-shell binary.
Supply absolute executable paths. All three hashes are recorded in the
schedule. Use a fresh directory. Preserve every failure.

```sh
python3 -B benchmarks/compat/protocol_smoke.py --dashdom "$DASHDOM" --lightpanda "$LIGHTPANDA" --chromium "$CHROME" --chromium-sha256 b1e32173f639e0eee91aae2fef4c370c623e3a26a7c9ba68a20349657ff41933 --host "QEMU WHPX 2 vCPU 3 GiB / 2 GiB cgroup" --blocks 6 --warm 4 --out target/three-new
python3 -B benchmarks/compat/protocol_smoke.py --check target/three-new
python3 -B benchmarks/compat/protocol_smoke.py --check docs/results/launch/protocol-three
python3 -B benchmarks/compat/test_protocol_smoke.py
```

The [compact conversation trials](../compact/) use the frozen paired
workload. For a new elapsed-time claim, follow the [original method](../../../BENCHMARKS.md)
with two independent 40-block trials, 20 tasks across five groups, matched
warmup and balanced order. All answers must be correct and the paired
95% upper ratio bound must be at most 0.80 in each trial. No group p95
can exceed 1.05 times the reference. The smoke above does not establish
those conditions.
