# Seven-day operations trial

Use this opt-in test to check one DashDOM build for **168 continuous hours**
on a synthetic loopback site. It extends the [session soak](SOAK.md) with
an executable and version check, wall-clock gap detection and a separate
weekly verifier. The regular soak command still stops at 24 hours.

A plan, a short trial and the simulated counters in the unit tests provide
no seven-day evidence. Only a completed run that passes the weekly verifier
can support that duration claim.

## Prepare without launching a browser

Use Python 3.11+ on Linux or Windows for the run. Use an operator-controlled
host that will stay awake for the week. Allow sufficient memory for four
workers plus Python. Choose an aggregate sampled memory budget before
starting. These examples use 512 MiB. Reserve a writable local directory
for a new checkpoint file.

Run from the source root. Replace `target/release/dashdom` with the trusted
binary path, including `.exe` on Windows. Use the exact expected MCP version
from the build record in place of `1.9.0`.

```sh
python -B benchmarks/compat/test_seven_day.py -v
python -B benchmarks/compat/seven_day.py plan --dashdom target/release/dashdom --version 1.9.0 --max-rss-mib 512
```

`plan` reads the executable bytes and prints a SHA-256 digest and settings.
It cannot detect the worker version. Compare the digest and expected version
against an independent build record. Keep both values with the host details,
source commit and budget. Protect the executable from replacement during
the run.

For a short preflight, pass the binary and expected version to the test
suite. The two-session smoke checks one complete round, then checks that a
deliberate version mismatch fails before the first page request.

```sh
python -B benchmarks/compat/test_seven_day.py --dashdom target/release/dashdom --version 1.9.0 -v
```

## Start only when ready for a week

The next command starts the full trial. Replace `SHA256` with the 64
lowercase hexadecimal digits verified above. Pick an unused checkpoint
name. Keep the process running in the foreground of a persistent session.

```sh
python -B benchmarks/compat/seven_day.py run --confirm-168-hours --dashdom target/release/dashdom --version 1.9.0 --sha256 SHA256 --max-rss-mib 512 --checkpoint week.json
```

The driver hashes the executable before launch. All four MCP handshakes
must agree with the pinned version before navigation begins. Workers stay
alive across rounds. Requests are restricted to a single temporary
`127.0.0.1` origin. There are no public URLs or third-party browsers.

Every minute the same 100 session names open fresh state across four workers.
The fixture holds all 100 initial requests at a barrier. A round checks a
click, a revisit, session closure, reopening with empty state and final
release. Each complete round requires 600 successful tool replies and 300
distinct GETs. The driver allows 30 seconds for startup and 30 seconds per
round. It can run one last round at the deadline. There are no retries,
process replacements or resumptions. The elapsed time includes the waits
between rounds and excludes startup and final cleanup.

## Inspect progress or check the final result

Use the same version, digest and budget. This command only reads the local
checkpoint and needs no executable.

```sh
python -B benchmarks/compat/seven_day.py check --checkpoint week.json --version 1.9.0 --sha256 SHA256 --max-rss-mib 512
```

Both `run` and `check` return zero only on accepted evidence. Inspect the
JSON `accepted` flag and `status`.

| Status | How to interpret it |
| --- | --- |
| `running_or_stopped` | The last checkpoint was in progress. Check the process and `checkpoint_utc`. A hard stop can leave this state indefinitely. |
| `interrupted` | The driver received a cancellation and saved partial counters. Check `clean_exit`. |
| `failed` | Inspect the phase, reason and counts. Look at `last_samples` in the checkpoint for affected slots and known diagnostic categories. |
| `rejected` | Check the supplied identity, budget, platform and file. A missing, malformed or inconsistent checkpoint cannot pass. |
| `passed` | The weekly checker verified the pinned identity, schedule, full counts, hourly observations and clean shutdown. |

Use Ctrl+C once for an orderly cancellation. Keep interrupted evidence
and start a new file for a fresh attempt. Never combine partial trials.
A hard stop can lose the current round. Checkpoints are replaced atomically
at startup, after each round and after shutdown. The file retains only
the latest session rows, aggregate counts, timing summaries and up to 168
hourly memory buckets. The verifier reads at most 256 KiB plus one byte.
The driver keeps a bounded timing histogram in memory.

### Check the Windows driver after reconnecting

A saved `running` checkpoint can outlive its driver. On the same Windows
host, keep an optional local `week-process.json` beside `week.json`.
Record the Python driver's numeric `Pid`, its exact UTC creation time
in `Started` and the sibling path in `Checkpoint`. For example, given
the PowerShell process object `$driver` from the original launch, the
following expression prints the JSON to save locally.

```powershell
[ordered]@{
    Pid = $driver.Id
    Started = $driver.StartTime.ToUniversalTime().ToString('o')
    Checkpoint = 'week.json'
} | ConvertTo-Json
```

Use the same path form for both files. For example, if `Checkpoint`
is `results/week.json`, pass `results/week-process.json`. Keep the
sidecar private because it may also contain local paths. The inspector
derives the checkpoint name from the supplied filename. It never opens
paths from JSON, starts a process or changes either file.

```sh
python -B benchmarks/compat/week_status.py --process week-process.json --version 1.9.0 --sha256 SHA256 --max-rss-mib 512
python -B benchmarks/compat/test_week_status.py -v
```

The inspector keeps the weekly verifier's `status` and `accepted` values.
Only a completed, verified trial exits zero. Read the separate `driver`
field to check whether the original process was observed at inspection.

| Driver | Meaning |
| --- | --- |
| `live` | The creation time matches to 100 ns and the process is still running. Check that later snapshots advance. |
| `exited` | The process with the recorded creation time has exited. |
| `missing` | The recorded PID is absent. |
| `pid_reused` | A process with a different creation time has that PID. Leave it alone. |
| `unverifiable` | The sidecar is missing or inconsistent, Windows could not confirm identity, or the host is unsupported. Investigate before starting another trial. |

If a missing or reused PID predates the estimated boot time by more
than two minutes, `boot_warning` reports `reboot_or_clock_change`.
Clock adjustments can mimic a reboot. Neither that warning nor the age
of the checkpoint proves a stop. A missing driver and an unfinished
checkpoint mean the trial lacks final evidence. Preserve that checkpoint,
record the observation separately and use a new filename for any fresh run.
The [interrupted v2.1.1 trial](../../docs/results/v2.1.1/week-interrupted.md)
includes an original checkpoint and the command to verify its status.

## Limits of the evidence

The driver rejects gaps above 90 seconds between round starts on either
the monotonic or wall clock. Backward wall-clock steps also fail. The
verifier cross-checks UTC timestamps against elapsed time. Keep system time
stable. These checks cannot prove uninterrupted activity between samples.

Every round requires all six verified replies for each of 100 sessions
and 300 distinct fixture requests. The checker rejects failure diagnostics
even when the summary says the trial passed. It checks integer counters,
compares latency percentiles with total active time and checks that the
reported maximum start gap can account for each hour's release samples.

A missing or over-budget memory sample fails the run. Samples cover the
combined worker RSS or working set at startup and after opening and releasing
sessions. Short peaks can go unseen and shared pages can be counted more than
once. These readings do not enforce an OS memory limit.

Archive the original checkpoint and build record. Summary checks cannot
authenticate a file or prove its provenance. A passing trial covers repeated
session lifecycles on one fixture, with idle intervals. Evaluate sustained
throughput, OS isolation, independent review and distinct website workflows
separately.
