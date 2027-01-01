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
three distinct GETs and six successful tool calls per tab in these two
modes, both overlap checks, complete memory samples and clean process exits.

### Exercise three APIs on every page

Add `--active-apis` to the scripted mode to include a per-tab IndexedDB
marker, a UTC date formatting check and a WebSocket that closes before
connecting. The open writes its own marker, the revisit reads it back
and the fresh session must find an empty database. This test checks the
socket's close event. It does not measure live connections.

Each worker sends all navigations before waiting for `output#ready` on
each tab. A page sets that ID only after its transaction finishes and
all three checks pass. Three waits raise the count to nine calls per tab.
At 500 tabs that's 4,500 calls, 1,500 HTTP requests and 1,500 waits.
The 5-second wait timeout fits inside the shared trial deadline.
See the [recorded runs](../../docs/results/active-tabs/).

```sh
python -B benchmarks/compat/test_active_scale.py --dashdom target/release/dashdom
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500 --javascript --active-apis --max-rss-mib 1024 --run > active.json
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500 --javascript --active-apis --max-rss-mib 1024 --check active.json
```

### Combine storage, Fetch, streams, ranges and cloning

Use `--javascript --active-apis --mixed-apis` to run the same lifecycle
with more work before each readiness signal. After the three checks above,
the page creates an object URL for a Blob containing the tab's marker.
It fetches the URL, revokes it and checks the response headers and body
stream. The stream must yield the marker and reach the end on the next
read. A cloned response and a structured clone of the Blob must each
return the same text. The page also selects the output contents with
a Range and checks its start offset.

The object URL stays in the page. The loopback server still expects
exactly three GETs per tab, and each tab still needs nine MCP calls.
The smoke test uses four tabs across two workers. The commands below
also show how to record and verify a 500-tab run with the same limits
as the three-API trial. The [Windows comparison](../../docs/results/mixed-tabs/)
includes both completed and stopped trials at 500 tabs and a separate
450-tab comparison.

```sh
python -B benchmarks/compat/test_mixed_scale.py --dashdom target/release/dashdom
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500 --javascript --active-apis --mixed-apis --max-rss-mib 1024 --run > mixed.json
python -B benchmarks/compat/scale.py --dashdom target/release/dashdom --sessions 500 --javascript --active-apis --mixed-apis --max-rss-mib 1024 --check mixed.json
```

### Limits and verification

Startup and all phases share `--timeout-seconds` (1–30, default 30).
Cleanup runs separately. `--max-rss-mib` (1–1024, default 512) limits the
sum of sampled worker RSS or Windows working sets after startup and each
phase. Shared pages may count repeatedly. Samples exclude the fixture,
can miss short spikes and cannot enforce an OS memory cap.

The offline checker compares the executable digest, topology, timing,
overlap and result counts against the supplied plan. The four modes have
different schemas. Both API tests also pin the generated pages, selector,
wait timeout and counts of calls and successful waits.
The checker rejects reports from another mode and incomplete trials.
It cannot establish report provenance.
This single-host trial measures simultaneous session state. Sustained
duration, real sites and distributed scheduling need separate tests.
