# Ten independent MCP sessions

For longer checks, the [concurrency driver](SOAK.md) uses up to 100
sessions across four persistent processes. The [HTTP/1.1 check](CONNECTIONS.md)
measures actual socket reuse and closure between sessions. Both use a
local fixture and require a build that accepts `--allow-origin`.

Run the [verification](sessions.py) with Python 3.11 or later and an
existing DashDOM executable. It needs only the standard library. The test
starts one MCP server with private network access for its temporary
loopback site. All ten sessions use the same origin and the same storage
keys.

```sh
python -B benchmarks/compat/sessions.py --dashdom target/release/dashdom
python -B benchmarks/compat/test_sessions.py
```

On Windows append `.exe` to the executable path. To retain the JSON
summary, redirect the first command's stdout to a file. A nonzero exit
code signals a failed check or an unavailable runtime.

| Phase | Evidence required for every session |
| --- | --- |
| Open | A distinct request reaches the server before any initial response is released. |
| Interact | A button reads the expected page variable, history entry, cookie and both web storage values. |
| Revisit | The server receives the correct cookie and the new document reads the expected cookie and storage. |
| Close | The process acknowledges the intended session ID. |
| Reopen | Reusing the same ID sends no cookie and returns empty cookie and storage values. |
| Release | The process acknowledges each final close and shuts down cleanly after stdin closes. |

The HTTP barrier waits up to ten seconds. Every phase submits ten MCP
requests before reading replies and matches results by JSON-RPC ID.
Success requires 10 pending initial requests at the same time, 30 distinct
verified HTTP requests, all 60 session checks and a clean process exit.
A partial run reports the failing phase and check counts. Session values
and raw error payloads are omitted.

This is a short functional check of overlapping local navigations and
independent session state in one process. It does not measure throughput,
sustained load, simultaneous CPU execution, site compatibility or OS-level
isolation.
