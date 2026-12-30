# Browser performance after the agent SDK changes

**The two trials showed no conclusive timing change.** On a shared
Windows 11 workstation, the v1.7 development build took 4.48% longer
in one paired trial and 0.79% less time in the other. Both 95% bootstrap
intervals include zero change.

The [20 local tasks](../../../benchmarks/workload.py) exercised the
existing full `dashdom mcp` browser. They covered documents, extraction,
dynamic pages, forms and navigation. The filenames refer to the build
that added the native reader. These measurements exclude `dashdom_read`,
project setup and the packaged Python and Node.js clients.

| Windows x64 build | Median per round | P95 per round | Highest sampled private memory | Executable bytes |
| --- | ---: | ---: | ---: | ---: |
| `679d0c7` baseline | 159.51 ms | 301.73 ms | 8,672 KiB | 15,436,288 |
| `9831804` candidate | 160.92 ms | 287.75 ms | 8,700 KiB | 15,636,480 |

Both are pre-release builds reporting version 1.4.0. The
[summary](reader-cost.json) identifies the binaries by SHA-256. The
baseline matches the candidate from the [previous comparison](../web-api/cost/realtime-cost.json).
The executable grew by 195.5 KiB. The highest private memory sample
rose by 28 KiB across 1,600 post-task samples per build. Memory runs
used one worker at a time. Brief peaks between samples can go unrecorded.

| Schedule seed | Median paired time change | 95% bootstrap interval | Candidate faster |
| --- | ---: | ---: | ---: |
| 375923 | +4.48% | −2.02% to +8.16% | 17 of 40 rounds |
| 887419 | −0.79% | −10.48% to +6.19% | 21 of 40 rounds |

Each trial compared 40 pairs of rounds after warm-up. A round sums the
MCP time for 20 tasks. The first table summarizes 80 measured rounds
per build. The paired changes use the candidate time divided by the
baseline time within each pair. Background load varied during the run.

The [raw records](reader-cost.jsonl.gz) cover 6,560 task executions
including warm-ups and separate memory runs, with 12,136 loopback
requests. All answers, tool calls and request sequences matched the
fixture. Replay the records and verify the baseline from the repository
root with Python 3.11 or newer.

```sh
python -B scripts/compare_builds.py --replay docs/results/agent-sdk/reader-cost.jsonl.gz
python -B scripts/test_compare_builds.py
```
