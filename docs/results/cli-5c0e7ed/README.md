# Reading a large static page on Windows

On the **4,083,881-byte page**, the optimized development build used
less peak working memory in all eight pairs. The median fell from
22.98 to 18.71 MiB. On the **4,157-byte page**, the median rose from
8.92 to 8.96 MiB. All 144 invocations returned the expected heading,
middle paragraph and footer after exactly one loopback GET each.

## Fresh CLI processes

Each row compares two builds on the same page. The time columns measure
elapsed milliseconds from launch to exit. The memory columns show peak
process working set in MiB. Changes compare unrounded medians within
one row. Negative numbers mean less time or memory.

| Build | Sources and raw data | Page | Base ms | New ms | Time | Base MiB | New MiB | Memory |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Optimized | [1638528 to 5c0e7ed](1638528-5c0e7ed.json) | small | 185.80 | 190.02 | +2.3% | 8.92 | 8.96 | +0.5% |
| Optimized | [1638528 to 5c0e7ed](1638528-5c0e7ed.json) | large | 211.96 | 185.42 | -12.5% | 22.98 | 18.71 | -18.6% |
| Debug | [6d44aaa to 29742e5](6d44aaa-29742e5.json) | small | 44.36 | 44.30 | -0.1% | 14.89 | 14.96 | +0.5% |
| Debug | [6d44aaa to 29742e5](6d44aaa-29742e5.json) | large | 176.14 | 213.20 | +21.0% | 28.10 | 23.97 | -14.7% |
| Debug | [29742e5 to 5c0e7ed](29742e5-5c0e7ed.json) | small | 136.66 | 155.88 | +14.1% | 14.87 | 14.79 | -0.5% |
| Debug | [29742e5 to 5c0e7ed](29742e5-5c0e7ed.json) | large | 449.01 | 516.30 | +15.0% | 23.91 | 23.85 | -0.3% |
| Debug | [6d44aaa to 5c0e7ed](6d44aaa-5c0e7ed.json) | small | 175.19 | 187.76 | +7.2% | 14.76 | 14.77 | +0.1% |
| Debug | [6d44aaa to 5c0e7ed](6d44aaa-5c0e7ed.json) | large | 427.50 | 459.38 | +7.5% | 28.04 | 23.94 | -14.6% |

The optimized candidate finished the large read first in five of eight
pairs. Debug timings sometimes went in the other direction. Background
load varied substantially between trials, including a concurrent
100-session endurance check. Compare only the two arms of a row.
These timings do not establish a general speedup.

- [1638528](https://github.com/DattaDhebe/dashdom/commit/1638528941de2e101a2ecbb27db304dc50ff9514)
  was the optimized [earlier development build](../engine-1638528/).
- [6d44aaa](https://github.com/DattaDhebe/dashdom/commit/6d44aaa19216586ead14017d3649cdb78b70a8a7)
  was a debug build of the v1.4.0 source.
- [29742e5](https://github.com/DattaDhebe/dashdom/commit/29742e5d6a62662a7abdf7c3b73645d8157521b5)
  added incremental parser input after decoding.
- [5c0e7ed](https://github.com/DattaDhebe/dashdom/commit/5c0e7edd808d276c35dac88defdffbc11353eee7)
  checks for byte order marks only at proposed chunk boundaries.

All four are Windows GNU source builds. The comparisons include every
change between the indicated revisions. The downloadable Windows binary
uses MSVC. Peak working set here covers a single static read with
JavaScript disabled. The separate browser study samples private memory
during warm automation tasks.

## Reproduce

Run the [CLI comparison](../../../benchmarks/PARSER.md) with two native
builds and eight pairs. Each trial used one additional warm-up pair per
page. The optimized trial added child CPU times. The driver subsequently
moved into `benchmarks/compat` to keep the original MCP harness unchanged.
The reports record the binary and script digests from each trial.

Run `python -B scripts/check_parser_reports.py` in the repository root
to verify the saved data offline. This checks the four file digests,
fixture and answer hashes, paired order, executable consistency, counters,
warm-up exclusions and table values. Repeating the network request count
check requires running the driver.
