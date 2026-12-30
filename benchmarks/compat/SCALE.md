# Check simultaneous native tabs

Use Python 3.11 or later on Linux or Windows with a trusted local DashDOM
binary. The default command prints a plan and hashes the executable without
starting a worker. The optional smoke suite launches at most four tabs.

```sh
python -B benchmarks/compat/test_scale.py --dashdom target/release/dashdom
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500
```

Choose a host with enough memory, sockets and file descriptors. A 500-tab
run needs 20 native processes and 500 concurrent loopback connections. Run
explicitly on an idle host and save the summary to a new file. Verify with
the same executable, counts and limits.

```sh
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500 --run > scale.json
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500 --check scale.json
```

The driver assigns up to 25 named sessions per process by default. Use
`--tabs-per-worker` to reduce that number. Limits are 20 processes,
500 sessions and one trial. Each process receives only the exact synthetic
loopback origin and runs navigations with JavaScript disabled.

The HTTP fixture holds every initial response until all distinct tabs
have requested their pages. After all opens succeed, the driver checks
each tab's original URL by snapshot before navigating or closing any tab.
A revisit must carry the individual cookie. After closing, the same ID
must reopen with no cookie and close successfully. Passing requires
three distinct GETs and six successful tool calls per tab, both overlap
checks, complete memory samples and clean process exits.

Startup and all phases share `--timeout-seconds` (1–30, default 30).
Cleanup runs separately. `--max-rss-mib` (1–1024, default 512) limits the
sum of sampled worker RSS or Windows working sets after startup and each
phase. Shared pages may count repeatedly. Samples exclude the fixture,
can miss short spikes and cannot enforce an OS memory cap.

The offline checker compares the executable digest, topology, timing,
overlap and result counts against the supplied plan. It cannot establish
report provenance. This single-host static test measures simultaneous
session state. Test JavaScript, sustained duration, real sites and
distributed scheduling separately.
