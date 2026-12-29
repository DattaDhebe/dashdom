# Engine verification for 5fd2016

[Linux x64 job](https://github.com/DattaDhebe/dashdom/actions/runs/52583230340/job/162705311046) ·
[Source](https://github.com/DattaDhebe/dashdom/commit/5fd2016614fc68da1b371757b56802a16b21cbc5)

These are development measurements. The executable still identifies itself
as 1.0.0. The tested source includes subsequent changes.

| Check | Evidence |
| --- | --- |
| Pinned URL constructor corpus | [987 passed, zero skipped and zero regressions](urls.json) |
| Scripted local actions | [57/57 on Linux x64](local-actions.json) |
| Concurrent sessions | [10 pending requests at once and 60/60 state checks on Linux](sessions.json) |
| Windows x64 GNU build | [10 pending requests and 60/60 checks](sessions-windows.json) |
| Public page reads | [16 clean matches and 32 partial matches across 100 sites](../web-reads/) |

The first three reports come from the Linux job. Windows session tests
used an optimized local build of the same source. Each session test
covered a single browser process, 30 loopback HTTP requests and clean
shutdown. This checks independent state over a short interval. It cannot
establish sustained throughput, process isolation or long-term stability.

The [separate Windows action comparison](../interactions/windows-57.json)
used a development debug build before the final crawler changes, Chrome
159.0.8154.112, Edge 159.0.4402.78 and Playwright Firefox 162.0.1.
Each engine passed all 57 tasks. The case and suite hashes match the
Linux run. The reports record their own executable hashes.

[Reproduce the action checks](../../../benchmarks/compat/INTERACTIONS.md) ·
[Run the session test](../../../benchmarks/compat/SESSIONS.md)
