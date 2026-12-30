# Check concurrent MCP sessions

Use Python 3.11 or later and a local DashDOM binary supporting
`--allow-origin`. Append `.exe` on Windows. The driver uses standard-library
modules and existing benchmark helpers. No desktop browsers are needed.

```sh
python -B benchmarks/compat/test_soak.py --dashdom target/release/dashdom
python -B benchmarks/compat/soak.py --dashdom target/release/dashdom --sessions 2 --rounds 2
```

The default is one round with two sessions. Run larger trials explicitly
on a machine with adequate resources. Use a new checkpoint filename per run.
These examples first check simultaneous requests and then exercise a worker
pool for a day. Set an optional `--max-rss-mib` for the whole pool.

```sh
python -B benchmarks/compat/soak.py --dashdom target/release/dashdom --sessions 100 --rounds 1 --checkpoint overlap.json
python -B benchmarks/compat/soak.py --dashdom target/release/dashdom --sessions 100 --duration-seconds 86400 --interval-ms 60000 --max-rss-mib 512 --checkpoint soak.json
python -B benchmarks/compat/check_endurance.py soak.json --dashdom target/release/dashdom --max-rss-mib 512
```

## Evidence

Each round opens 1–100 named sessions. Four persistent MCP processes
handle 25 sessions each at 100. Every process stays within the existing
32-session limit and can contact only the synthetic loopback origin. The
server holds every initial GET until all distinct requests arrive.
`peak_pending_initial_requests` measures this overlap. `peak_open_sessions`
counts verified open replies before closing tabs.

One sample is one complete session in a round. The same tab ID receives fresh
data each round. A click checks its document variable, history, cookie, both
storage areas and their initial empty state. A revisit checks the HTTP cookie
and both storage values. The driver closes the session, reuses its ID, checks
for empty state and closes it again. A passing round requires all six replies
for each session and exactly three distinct HTTP requests per session.

`worker_startup_ms` covers process creation through the MCP handshake and
tool listing. `session_completion_ms` uses nearest-rank p50, p95 and p99
of successful rounds only. Each sample spans the common start of the round
through its final close reply, rounded up to milliseconds. It includes
barrier and peer delays. `elapsed_seconds` includes pacing and checkpoint
writes during the run. `active_ms` sums time spent in completed rounds.

Memory is the sum of the workers' resident sets on Linux or working sets
on Windows, sampled after startup and after each open and release phase.
Shared pages can count multiple times and brief spikes can go unseen.
Missing readings are counted. A configured memory limit stops the run on
an unavailable or excessive reading. This check cannot enforce an OS limit.

The driver groups release samples by elapsed hour at round start. The final
round at the deadline joins hour 24. Each bucket records a count, minimum,
maximum and sum in bytes across all workers. The checker reports the mean
after tab closure for each hour. This series can reveal sustained growth
even when the pool stays under budget. A rising working set alone cannot
distinguish a leak from allocator reuse. Older reports lack the series and
return an empty list of hourly means.

## Bounds and interruptions

Choose 1–1000 rounds or 1–86400 seconds. Duration mode schedules rounds
every 100–60000 ms, by default every 5000 ms. It runs a final round at the
deadline if needed. Startup and each round have independent deadlines of
1–30 seconds, default 30. An excessive gap between round starts fails the
run. Workers stay alive between rounds while individual tabs are closed.

The first failed round stops the test. Check `samples_passed`,
`samples_failed`, `samples_incomplete` and `last_samples` for slot and phase
details. Aggregate timings use a bounded histogram. Only the latest round's
sample details are retained. Reports exclude page contents, session data,
paths to executables and raw worker errors.

For a failed round, `failed_phase_ms` measures the phase up to the stop
decision. Failed slots include the zero-based worker number. Returned
errors include `batch_elapsed_ms` from the start of that worker's batch.
The driver distinguishes JSON-RPC errors (`rpc`), MCP tool errors (`tool`),
wrong content (`state`) and malformed exchanges (`protocol`). It keeps
only reserved RPC error numbers and known browser code/stage pairs or
fixed script error categories. `fixture_errors` counts failures by HTTP
fixture step. Older reports used `tool` for either RPC or tool errors.
There is no retry within a run.

Checkpoints record startup, the first completed round, subsequent progress
around once per minute and the final status. The driver replaces the
summary atomically. Ctrl+C requests shutdown and a partial report. Workers
that do not exit after stdin closes are terminated. A nonzero exit code or
any status other than `passed` signals an incomplete or failed trial. Start
a new run after interruption to measure continuous duration.

The [offline endurance check](check_endurance.py) accepts only a completed
24-hour report for 100 overlapping sessions on four workers. It checks
the request totals, session lifecycle counts, timing consistency, final
slot outcomes, memory samples, configured budget and clean shutdown.
It hashes the supplied executable without running it. For archived data,
replace `--dashdom PATH` with `--sha256 DIGEST` from the build record.
Use the budget agreed before starting the test. The example permits
512 MiB of aggregate sampled working memory. A missing sample fails
that check. Summary validation cannot prove a report's provenance or
exclude memory peaks between samples.

This fixture repeats one synthetic workflow. Record the observed session
count, topology, duration and executable digest with any published result.
Verify 300 distinct workflows, public site coverage and matched browser
performance separately.
