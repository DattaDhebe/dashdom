# Cost of the web API changes

The early v1.6 build took **4.7% to 7.6% longer** per matched round
in two local timing trials. Sampled private memory rose by **124 KiB**.
Both builds returned the expected answer and request sequence on every
task. Neither build reached 60 ms per round or 6 MiB.

| Windows x64 GNU build | Median for 20 tasks | P95 | Highest sampled private memory | Executable bytes |
| --- | ---: | ---: | ---: | ---: |
| [5c0e7ed](https://github.com/DattaDhebe/dashdom/commit/5c0e7edd808d276c35dac88defdffbc11353eee7) · baseline | 120.09 ms | 152.18 ms | 8.10 MiB | 14,587,904 |
| [77a1148](https://github.com/DattaDhebe/dashdom/commit/77a1148eecd77feaeaa6568dbf970399d7f95925) · candidate | 127.95 ms | 168.41 ms | 8.22 MiB | 14,684,672 |

The [report](report.json) identifies the executables by SHA-256. Both
are optimized local builds that identify themselves as 1.4.0. This
comparison covers all changes between the two snapshots, including DOM,
history, storage, modules and runtime setup. It cannot isolate any one
change. The [earlier six-browser trial](../../engine-5c0e7ed/) ran at a
different time under different load. Use its own timings for browser ratios.

## Paired timing

| Frozen schedule seed | Median change in paired time | 95% bootstrap interval | Candidate faster |
| --- | ---: | ---: | ---: |
| 375923 | +7.63% | +4.71% to +13.50% | 7/40 |
| 887419 | +4.70% | +0.41% to +10.43% | 14/40 |

Each trial started fresh MCP processes for both builds. Each worker
ran the same 20 warm-up tasks followed by 40 rounds of 20 local tasks.
The original [schedule](../../../../benchmarks/workload.py) balances
which build goes first. Within each round both workers see the same
URLs and content, one worker at a time. Eight tasks exercise dynamic
pages or forms. The rest cover documents, extraction and navigation.

Round times sum per-task MCP durations, including any waits. Process
startup, warm-up and resource sampling are excluded. The first table
uses independent medians over 80 measured rounds per build. The second
uses the median of each round's candidate time divided by the matching
baseline time. The intervals resample 40 round ratios 10,000 times
per trial. They do not account for changes in workstation load.

## Memory and correctness

Memory used separate runs with one active worker, reversing build order
in the second trial. The maximum covers 1,600 private commit samples
per build taken after tasks. Brief peaks may be higher. Two session
endurance runs were active on this shared Windows 11 workstation.
The [samples](samples.jsonl.gz) cover 6,560 tasks including warm-ups
and 12,136 loopback requests. The runner checks exact answers, expected
MCP calls, request accounting, timeouts and worker shutdown.

## Locale support

We repeated the same local workload on Windows 11 using optimized GNU
builds immediately before and after adding ICU4X locale support. The
[summary](intl-cost.json) and [raw records](intl-cost.jsonl.gz) include
the executable hashes. Both binaries still report 1.4.0.

| Revision | Executable | Median for 20 tasks | Peak sampled private memory |
| --- | ---: | ---: | ---: |
| `807c1f5` before | 14,716,416 bytes | 130.60 ms | 7.48 MiB |
| `5d78b9e` with locales | 15,229,952 bytes | 132.16 ms | 8.23 MiB |

The executable grew by 501.5 KiB. The maximum across 1,600 private
memory samples per build rose by 760 KiB. The independent medians
above and the paired ratios below summarize the same measurements
in different ways. Both paired intervals cover zero change, so the
trial does not establish a speedup or slowdown.

| Seed | Median paired change | 95% bootstrap interval | Candidate faster |
| --- | ---: | ---: | ---: |
| 375923 | −2.26% | −4.24% to +1.89% | 23/40 |
| 887419 | −1.44% | −5.59% to +3.02% | 22/40 |

All tasks passed. The host was shared, with two ongoing session
endurance tests and other CPU activity. The workload checks the cost
of including the API on ordinary pages. It does not time locale
operations themselves. Replay both timing and memory records offline.

```sh
python -B scripts/compare_builds.py --replay docs/results/web-api/cost/intl-cost.jsonl.gz
```

## Event streams, workers and sockets

We repeated the 20-task workload with the [locale build](intl-cost.json)
as the baseline and [the WebSocket build](https://github.com/DattaDhebe/dashdom/commit/679d0c7a1917c9407f08e93baded2a142c4057ae)
as the candidate. Both are optimized Windows x64 GNU binaries. The
candidate includes server-sent events, dedicated workers and WebSocket
text messages. The workload exercises ordinary pages. It does not
start those new APIs or measure their throughput.

| Build | Executable bytes | Median for 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: | ---: |
| `5d78b9e` | 15,229,952 | 135.09 ms | 200.26 ms | 8,424 KiB |
| `679d0c7` | 15,436,288 | 138.00 ms | 233.05 ms | 8,256 KiB |

The executable grew by 201.5 KiB. Sampled private memory peaked
168 KiB lower across 1,600 samples per build. Both builds returned
the expected answers and request sequences. Both missed 60 ms and
6 MiB. Each timing trial compares 40 paired rounds.

| Seed | Paired change | 95% bootstrap interval | Candidate faster |
| --- | ---: | ---: | ---: |
| 375923 | +3.09% | −0.16% to +7.93% | 15/40 |
| 887419 | +2.20% | −1.66% to +8.11% | 15/40 |

Both intervals include zero. This shared Windows 11 workstation also
ran endurance tests and other workloads. These samples do not establish
a consistent change in timing. Compare the [summary](realtime-cost.json)
with the [raw samples](realtime-cost.jsonl.gz) using

```sh
python -B scripts/compare_builds.py --replay docs/results/web-api/cost/realtime-cost.jsonl.gz
```

## Loading IndexedDB on demand

We kept the original implementation. A [prototype](on-demand.patch)
loaded the IndexedDB binding on the first read of a database global.
Pages that never opened a database could skip loading that bytecode.
The experiment passed the existing tests and one additional test for
microtask order and global overrides. It did not establish a consistent
speed or memory benefit on this workload.

The [first run](on-demand.json) used `77a1148` as baseline and the
prototype as candidate. The [repeat](reversed.json) swapped both slots.
In the table, a negative value means the **candidate** took less time.
Each interval includes zero.

| Candidate | Seed | Paired change | 95% bootstrap interval | Candidate faster |
| --- | ---: | ---: | ---: | ---: |
| On demand | 375923 | −0.46% | −5.69% to +2.67% | 22/40 |
| On demand | 887419 | −1.56% | −5.80% to +2.47% | 22/40 |
| Original | 375923 | +0.29% | −2.41% to +9.15% | 19/40 |
| Original | 887419 | −0.47% | −6.03% to +0.87% | 24/40 |

| Sampled private memory | Original | On demand |
| --- | ---: | ---: |
| [First run](on-demand.jsonl.gz) | 7,784 KiB | 8,212 KiB |
| [Reversed run](reversed.jsonl.gz) | 8,516 KiB | 8,292 KiB |

These rounds measure ordinary browsing with no database operations.
They cannot establish the cost of the first database access. To reproduce
the prototype, apply the patch with `git apply` to a fresh checkout of
`77a1148`, build in release mode and repeat the commands below with the
two executables in both orders. The replay tests check both runs.

## Runtime decision

Keep the locked [rquickjs 0.15.0](https://github.com/DelSkayn/rquickjs/releases/tag/v0.15.0)
bindings for now. Both builds use those bindings and their bundled
QuickJS-NG 0.18.0. On 30 December 2026 the [Rust package index](https://index.crates.io/rq/ui/rquickjs)
listed 0.15.0 as its latest release. [QuickJS-NG 0.19.0](https://github.com/quickjs-ng/quickjs/releases/tag/v0.19.0)
is a separate upstream release. It was not tested here.

When a newer binding is available, hold the DashDOM source and compiler
settings fixed. Compare the [API cases](../), URL corpus and framework
tests, then repeat this timing and memory run before updating the lockfile.

## Reproduce

Replay offline from the project root with Python 3.11 or later.

```sh
python -B scripts/compare_builds.py --replay docs/results/web-api/cost/samples.jsonl.gz
python -B scripts/test_compare_builds.py
```

For a new run build each revision in its own checkout with
`cargo build --locked --release`. The recorded host used Rust 1.101.0,
Python 3.13.11 and psutil 7.2.2. On Windows, pass both paths and a fresh
output filename. No external sites or browser installations are needed.

```powershell
python -B scripts/compare_builds.py --baseline .\before\dashdom.exe --candidate .\after\dashdom.exe --out .\comparison.jsonl.gz
```
