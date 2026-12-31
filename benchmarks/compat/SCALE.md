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

For a scripted trial, add `--javascript` to both commands. The
[published trials](../../docs/results/page-startup/#500-simultaneous-tabs)
used a 1,024 MiB aggregate sampling budget for the scripted mode.

```sh
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500 --javascript --max-rss-mib 1024 --run > scripted.json
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500 --javascript --max-rss-mib 1024 --check scripted.json
```

The driver assigns up to 25 named sessions per process by default. Use
`--tabs-per-worker` to reduce that number. Limits are 20 processes,
500 sessions and one trial. Each process receives only the exact synthetic
loopback origin. JavaScript is off by default.

The HTTP fixture holds every initial response until all distinct tabs
have requested their pages. After all opens succeed, the driver checks
every original document before navigating or closing any tab. Static
trials use a snapshot to check each URL. Scripted trials click the
fixture's Read button. The handler must return the tab's own document
variable, cookie, history and both storage values. It must also report
that both stores were initially empty. The revisit must retain the
stored values. A reused session ID must have empty stores.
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
overlap and result counts against the supplied plan. The two modes have
different schemas, operation counts by phase and memory sample labels.
The checker rejects mixed reports. It cannot establish report provenance.
This single-host trial measures simultaneous session state. Sustained
duration, real sites and distributed scheduling need separate tests.
