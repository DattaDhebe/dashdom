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
