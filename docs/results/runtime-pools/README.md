# Memory and timing with ten simultaneous tabs

Opening ten JavaScript tabs together used less private memory in
[607fbc0](https://github.com/DattaDhebe/dashdom/commit/607fbc0e82e96aac0e192a6de8d3f2b0fe6f0b4a)
than in [0cdcfcc](../message-channels/) in four comparisons. Median
paired savings ranged from **0.28 to 1.00 MiB per process**. The timing
measurements were inconclusive.

![Four ten-tab trials show lower private memory and uncertain time savings](opens.svg)

We measured two development builds on a shared Windows x64 computer
with 16 logical processors on 1 January 2027. The binaries both report
version 2.1.1. They differ from the [published executable](../v2.1.1/).
The comparisons use the SHA-256 of each binary. A separate stability
trial was running on the machine. This is a local loopback study.

## What changed

- The source CLI now starts at most eight Tokio workers for MCP and
  two for navigation by default. Existing settings of
  `TOKIO_WORKER_THREADS` still take precedence. The crawler keeps its
  previous scheduling. Setup, help and version output skip the runtime.
- The DOM counts elements before allocating the lookup tables for
  element references. It skips a second walk to detach template fragments
  when there are none. Text and comments still acquire handles on demand.
- Each scripted page keeps its own JavaScript thread and heap.
  See the [runtime architecture](../../ARCHITECTURE.md#runtime-workers-in-source-builds).

## Reading the comparison

Each row compares 30 pairs of fresh processes with alternating launch
order. Each process opens ten sessions against one local HTTP server.
The server waits for all ten initial requests before releasing any
response. The timer runs from that release to the tenth verified reply.
At that point the driver samples private memory across the entire
process. A sample can miss earlier peaks.

The standard page saves session state and installs a click handler.
Each large page also contains 1,000 divs with a span inside each div.
Its script must find all 1,000 spans before setting state and installing
the handler. Both workloads check the click result, revisit the origin,
close the session, reopen it with empty state and close it again.
Across four trials each build completed **7,200 checks** and 3,600
verified HTTP requests with clean exits.

| Workload | 0cdcfcc median | 607fbc0 median | Median paired savings | 95% bootstrap interval |
| --- | ---: | ---: | ---: | ---: |
| [Standard](standard/report.json) | 18.31 MiB | 17.73 MiB | 0.28 MiB | 0.06 to 0.78 MiB |
| [Standard repeat](standard-repeat/report.json) | 18.72 MiB | 18.29 MiB | 0.42 MiB | 0.02 to 0.66 MiB |
| [Large DOM](dense/report.json) | 36.35 MiB | 35.32 MiB | 1.00 MiB | 0.36 to 1.29 MiB |
| [Large DOM repeat](dense-repeat/report.json) | 35.82 MiB | 35.15 MiB | 0.79 MiB | 0.31 to 1.25 MiB |

| Raw observations | 0cdcfcc median | 607fbc0 median | Median paired time saved | 95% bootstrap interval |
| --- | ---: | ---: | ---: | ---: |
| [Standard](standard/opens.jsonl) | 59.62 ms | 60.03 ms | −0.62 ms | −3.18 to 5.08 ms |
| [Standard repeat](standard-repeat/opens.jsonl) | 52.50 ms | 46.08 ms | +3.59 ms | −0.92 to 7.95 ms |
| [Large DOM](dense/opens.jsonl) | 76.76 ms | 79.70 ms | −1.80 ms | −7.31 to 4.08 ms |
| [Large DOM repeat](dense-repeat/opens.jsonl) | 89.81 ms | 90.71 ms | −1.79 ms | −6.32 to 3.23 ms |

Savings are computed within each pair before taking the median.
Subtracting the two column medians can give a different number. Each
interval describes one workload and trial. All four time intervals
include zero. A general speedup or equal performance remains unproven.

### Intermediate build

An exploratory two-worker MCP build had slower full lifecycle times on
large documents. We tested an eight-worker cap to retain more parallelism.
Before changing DOM allocation, we measured that cap alone with the same
two workloads. The first large-page trial showed a slowdown and the
repeat was inconclusive. These four recordings use the intermediate
binary identified as `POOL` in [the replay script](../../../scripts/render_runtime.py).
It combines the 0cdcfcc engine with the CLI changes in 607fbc0.
Different trial times and system load prevent isolating the effect of
the DOM change by subtracting the two sets of measurements.

[Standard](pool-only/standard/report.json) ·
[Standard repeat](pool-only/standard-repeat/report.json) ·
[Large DOM](pool-only/dense/report.json) ·
[Large DOM repeat](pool-only/dense-repeat/report.json)

## Twenty tasks in one process

The original workload runs 80 measured rounds per build, split between
two schedules. Each trial separately samples private memory after 1,600
tasks per build. Both trials recorded a lower highest sample for 607fbc0.
The four paired timing intervals included a ratio of 1.

| Trial | Build | Median per 20 tasks | P95 | Highest private memory sample |
| --- | --- | ---: | ---: | ---: |
| [First](paired.json) | 0cdcfcc | 148.23 ms | 185.43 ms | 9.40 MiB |
| [First](paired.json) | 607fbc0 | 146.02 ms | 189.30 ms | 8.59 MiB |
| [Repeat](repeat.json) | 0cdcfcc | 131.36 ms | 173.84 ms | 9.76 MiB |
| [Repeat](repeat.json) | 607fbc0 | 135.93 ms | 165.45 ms | 9.01 MiB |

Earlier [message-channel trials](../message-channels/#timing-and-private-memory)
observed peaks above 10 MiB on 0cdcfcc in two trials. Neither baseline run here
reproduced those peaks. The original cause remains unknown. The
[raw first trial](paired.jsonl.gz) and [raw repeat](repeat.jsonl.gz)
preserve task responses, request sequences and resource measurements.

## Compatibility and concurrency

- [64/64 public MCP reads](mcp.json) passed on eight URLs with four rounds
  each of Markdown and CSS checks. Five URLs are DashDOM documentation.
  The broader [100-site study](../web-reads/) has a different scope.
- [Production React](react.json) mounted and hydrated through message
  channels. Both paths completed five GETs and closed cleanly.
- The [v1.0.0 contract and clients](legacy.json) passed 22 MCP schemas
  and 11 loopback requests.
- With the default pool, [100 sessions](sessions.json) across four
  processes completed 1,000 lifecycles in ten rounds. Peak combined
  working set was 194.7 MiB over 21 samples. This short trial establishes
  concurrency only.
- The separate [500-tab trial](script-500.json) used 20 processes with
  two Tokio workers each. It verified 3,000 tool calls and 1,500 HTTP
  requests. Peak combined working set over seven samples was 970.8 MiB,
  under the 1,024 MiB budget and above the previous 959.4 MiB sample.
  This harness fixes the worker count, so it cannot compare defaults.

## Reproduce

Build the two linked revisions from separate checkouts using
`cargo +stable-x86_64-pc-windows-gnu build --locked --release --bin dashdom`.
Keep the same compiler, linker and flags for both. Use Python 3.11+
on Windows with psutil 7.2.2 and no worker override. Follow the
[ten-tab instructions](../../../benchmarks/compat/STARTUP.md)
with `--pairs 30` and new directories for both repetitions.
Add `--dense` for larger pages. For the single-process study use
`python -B scripts/compare_builds.py --baseline BEFORE.exe --candidate AFTER.exe --out NEW.jsonl.gz`.

To verify the saved results offline, run from the repository root.

```sh
python -B scripts/test_compare_startup.py
python -B scripts/render_runtime.py --check
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B benchmarks/compat/scale.py --sha256 8abd7aa09ac1558f3cc4a215d1ec7192b1fede207492b826786a47e67cb79dcf --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/runtime-pools/script-500.json
```
