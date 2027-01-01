# Ten concurrent JavaScript sessions

Use [compare_startup.py](../../scripts/compare_startup.py) to measure how long
two DashDOM builds take to open ten scripted pages at once. Every observation
uses a fresh MCP process and the [session isolation fixture](sessions.py).
The primary result, `open_ms`, starts when the local HTTP server is ready to
release all ten responses. It ends after the client verifies the final open.

## Record a comparison

Use Windows, Python 3.11 or later and two trusted local executables. Build
both with the same target, optimization profile, compiler and features.
The recorder checks executable hashes and MCP versions. Keep the build
settings and source revisions with the results. Let builds and other heavy
jobs finish before recording.

The commands below run from the repository root in PowerShell. Install
psutil in the recording environment if needed. Recordings use each binary's
default worker pool. The recorder stops before launching either process
if `TOKIO_WORKER_THREADS` is set in its environment.

```powershell
python -m pip install psutil==7.2.2
$before = 'target/before/release/dashdom.exe'
$after = 'target/after/release/dashdom.exe'
python -B scripts/compare_startup.py --baseline $before --candidate $after --pairs 20 --out target/startup-pairs
```

Choose a fresh `--out` directory. The default is 20 pairs, or 40 worker
processes in sequence. An even count from 2 through 1000 keeps first
positions balanced. Odd pairs run the baseline first and even pairs run
the candidate first. Each worker closes before the next one starts. There
are no discarded warm-ups or retries.

For a quick check of the setup, use `--smoke` in place of `--pairs 20`.
Only this mode accepts identical executables. It runs two pairs and omits
confidence intervals. Use the results solely to check the harness.

### Larger documents

Add `--dense` to exercise HTML parsing, DOM indexing and selector matching
during each simultaneous open. The server prepends 1,000 sibling divs,
each containing one span, to each initial response. The script must find
exactly 1,000 matches for `div.tile > span` before it sets storage or
registers the button handler. The click and revisit checks require both
effects. The subsequent documents stay the same size as the standard
fixture. Neither fixture downloads external assets.

```powershell
python -B scripts/compare_startup.py --dense --baseline $before --candidate $after --pairs 30 --out target/dense-pairs
python -B scripts/compare_startup.py --dense --replay target/dense-pairs
```

The two workloads have distinct recording formats. Use `--dense` on
both commands for the larger pages and omit it on both for the original
pages. A mismatched replay fails. Compare builds within each workload.

## What a worker does

The client initializes MCP and discovers the available tools. It sends ten
navigation calls before reading the replies. The fixture binds to
`127.0.0.1` on an ephemeral port. The worker permits private-network
requests so it can load the fixture. All pages, scripts and navigations
in this test stay on that one loopback origin.

The server holds the initial responses until ten different session
requests are pending. It samples worker resources and starts the open
clock immediately before releasing the barrier. The client checks each
reply by JSON-RPC ID and records its elapsed time. After the tenth verified
open it samples the worker again.

Each session must pass six checks. The client opens the page, clicks a
button to read session-specific state, revisits the origin, closes the
session, reopens it with empty state and releases it. The fixture verifies
cookies, local and session storage, history state and JavaScript state.
Each worker must complete all 60 checks, issue exactly 30 verified HTTP
requests, reach ten simultaneous initial requests and exit cleanly. A
failed attempt stops collection. Keep `opens.jsonl` for diagnosis and use
a new directory for the next run.

## Read the results

| Field in `report.json` | Measurement |
| --- | --- |
| `open_ms` | HTTP barrier release through the tenth verified open, including loopback delivery and MCP decoding |
| `batch_ms` | Start of open dispatch through the tenth verified open, including the wait for all requests |
| `launch_to_open_ms` | Worker launch through the tenth verified open, including MCP initialization and setup |
| `open_cpu_ms` | Worker user plus kernel CPU time between the two resource samples |
| `cpu_to_open_ms` | Cumulative worker CPU time at the end of opening |
| `private_at_open_mib` | Windows process private commit sampled after the final open, in MiB |
| `private_change_mib` | Change in private commit between the two samples |
| `all_checks_ms` | First dispatch through all six phases, including sampling overhead and excluding shutdown |

CPU time includes all worker threads. Windows can report the same CPU
counter at two nearby instants. Private commit can fall between samples,
and short peaks may go unobserved. The process is fresh for every run.
Operating system caches can stay warm. Results describe this workload on
the measured host. They do not establish a general website speedup.

The summary reports per-build medians and nearest-rank P95 values. For
each pair it subtracts the candidate value from the baseline value.
Positive savings mean the candidate used less. For elapsed time it also
divides baseline by candidate before taking the median. A median speedup
above 1 favors the candidate. Inspect the results for both launch orders.

The 95% intervals use 10,000 bootstrap samples of the paired differences
or ratios with replacement, seed 202012, and the 2.5th and 97.5th
percentiles of the resampled medians. Small samples and changes in host
load can make these intervals misleading. If the speedup interval spans
1, report the timing difference as inconclusive.

## Verify saved measurements offline

Keep `opens.jsonl` and `report.json` together with the matching checkout.
Use Python 3.11 or later on any platform. Replay and the unit tests need
only the standard library and launch no worker.

```sh
python -B scripts/compare_startup.py --replay target/startup-pairs
python -B scripts/test_compare_startup.py -v
```

For recording or replay, pass both `--baseline-sha256` and
`--candidate-sha256` with independently trusted lowercase digests to
check the two identities and their order. Replay checks the harness
hashes, raw file digest, worker order, counters, timing records, resource
samples and recomputed summary. It checks the recorded outcomes without
repeating the MCP exchange. The files alone cannot establish who produced
the measurements.

## Check the published ten-session comparison

The [v2.0.2 report](../../docs/results/v2.0.2/#ten-concurrent-javascript-opens)
compares two Windows x64 downloads. Each step in the chart marks the
median time to the first, second or subsequent verified reply. The last
step marks the tenth reply. The displayed ratio uses the median of
the within-pair ratios, which can differ from dividing the two final
step times.

The renderer replays the observations and checks both executable hashes
against the release package records. Run from the repository root.

```sh
python -B scripts/render_startup.py docs/results/v2.0.2/startup --baseline 2.0.1 --check
python -B scripts/render_startup.py docs/results/v2.1.0/startup --baseline 2.0.2 --check
python -B scripts/test_render_startup.py
```
