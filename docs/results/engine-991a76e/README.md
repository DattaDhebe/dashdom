# DashDOM engine checks for 991a76e

[Engine source](https://github.com/DattaDhebe/dashdom/commit/991a76e427c31973e99047b7bcb416eef76d160c) · [Previous build](../engine-5c0e7ed/) · [Test procedure](../../../benchmarks/compat/SOAK.md)

The optimized Windows x64 GNU executable includes the reviewed button
implementation. This development build still reports version 1.4.0.
The Windows release package uses MSVC. Compare the executable digest in
each report before combining results.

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
