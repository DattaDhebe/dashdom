# Simultaneous static browser sessions

On a shared Windows 11 x64 workstation, two optimized GNU builds each opened
**500 live sessions across 20 native MCP processes**. A loopback server
withheld the first response until all 500 requests arrived. Each session
then returned its own URL before any session closed. Revisits kept the
expected cookie. Reopening the same ID started with an empty cookie jar.
All processes exited cleanly.

| Source | Reported version | Processes | Live tabs | GETs | Tool calls | Elapsed | Sampled working set |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [a66b029](https://github.com/DattaDhebe/dashdom/commit/a66b029d7f2f57c05dc8c71ff89968368b0df703) | 1.4.0 | 4 | [100](scale-100-a66b029.json) | 300 | 600 | 309 ms | 50.0 MiB |
| [a66b029](https://github.com/DattaDhebe/dashdom/commit/a66b029d7f2f57c05dc8c71ff89968368b0df703) | 1.4.0 | 20 | [500](scale-500-a66b029.json) | 1,500 | 3,000 | 3,337 ms | 250.7 MiB |
| [4275478](https://github.com/DattaDhebe/dashdom/commit/4275478e0e34a957a61e8b5d67a86417e7a2756a) | 1.6.0 | 4 | [100](scale-100-4275478.json) | 300 | 600 | 228 ms | 50.9 MiB |
| [4275478](https://github.com/DattaDhebe/dashdom/commit/4275478e0e34a957a61e8b5d67a86417e7a2756a) | 1.6.0 | 20 | [500](scale-500-4275478.json) | 1,500 | 3,000 | 3,093 ms | 249.4 MiB |

The builds predate the v2.0 version change. Source and executable digests
identify them. The second build includes the queued button fix. These
static tests ran with JavaScript off. They cannot measure the effect of
that fix on interactive pages.

Elapsed time includes worker startup and the six operations per tab.
Final process cleanup is checked separately. The working set is the highest sum
across processes at any of seven sampling points. Shared pages can be counted repeatedly. Brief spikes may be missed.
Each trial used a 512 MiB sampled budget and a 30-second deadline.

This is one short run at each size on each build. A second machine,
network transport, production load, JavaScript and week-long uptime
require separate tests. The [scheduler](../../../integrations/cluster/)
also has a 500-lease simulation. The results here use real native workers.

## Check the saved summaries

Use Python 3.11 or later at the repository root. These commands check
the plans, executable IDs and counts without launching workers.

```sh
python -B benchmarks/compat/scale.py --sha256 c95c656a266c7a76f7e5a15f873f0243a78bc0fa3e1f88f5bd97b0dd39e68608 --sessions 100 --check docs/results/static-sessions/scale-100-a66b029.json
python -B benchmarks/compat/scale.py --sha256 c95c656a266c7a76f7e5a15f873f0243a78bc0fa3e1f88f5bd97b0dd39e68608 --sessions 500 --check docs/results/static-sessions/scale-500-a66b029.json
python -B benchmarks/compat/scale.py --sha256 fc16f5e937ff9a411940bb1614ffdf88da3c506981834e2b502dcf6ff17d5956 --sessions 100 --check docs/results/static-sessions/scale-100-4275478.json
python -B benchmarks/compat/scale.py --sha256 fc16f5e937ff9a411940bb1614ffdf88da3c506981834e2b502dcf6ff17d5956 --sessions 500 --check docs/results/static-sessions/scale-500-4275478.json
```

The [test procedure](../../../benchmarks/compat/SCALE.md) describes how
to run a fresh trial with a trusted executable.
