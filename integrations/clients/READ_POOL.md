# Run independent page reads

Use this optional Python source client for authorized public pages. It needs
Python 3.11 or later, a local binary with `--allow-origin` and the matching
[isolation helpers](../isolation/README.md) from the same checkout.
Each job navigates to one page, optionally extracts text by CSS selector
and closes the session. The worker runs no JavaScript by default. Jobs
cannot change worker settings, invoke other MCP tools or enable private
network access.

```python
from integrations.clients.read_pool import ReadPool

with ReadPool("target/release/dashdom", workers=2, per_origin=1,
              capacity=8, allowed_origins=["https://example.org"]) as pool:
    pending = [pool.submit(url, selector="h1", limit=5)
               for url in ("https://example.org/", "https://example.org/news")]
    for task in pending:
        print(task.result()["texts"])
```

`submit` returns a `concurrent.futures.Future`. A result contains `url`,
`status`, `title` and `text`. Supplying a selector adds `texts`. Inspect
the HTTP status and treat all page data as untrusted. `ReadError` signals
a failed read or worker reset. Tasks are never retried.

For pages that require scripting, set `javascript=True` when constructing
the pool, or pass `--javascript` on the command line. Page scripts can make
same-origin requests that change server state. Use this mode only on
sites where you have permission to run scripts. The worker checks the
initial origin on redirects and script requests. The per-origin limit
counts jobs, so a script can start more than one request within that limit.

The pool visits the individual URLs you provide. For automatic link
discovery, robots rules and shared pacing, use the
[crawler](../../docs/CRAWLING.md).

## Scheduling and cleanup

| Python setting | Default | Range and behavior |
| --- | --- | --- |
| `javascript` | false | Enable supported page scripts for this pool. Jobs cannot override this setting. |
| `workers` | 2 | 1–16 worker slots. Each starts its own MCP process on demand. |
| `per_origin` | 1 | 1 through `workers`. Other origins can proceed while one is busy. |
| `capacity` | 16 | `workers` through 256, including queued and running work. A full pool raises `BufferError`. |
| `idle_seconds` | 30 | 1–3600. Idle processes exit without another submission. |
| `max_reads` | 100 | 1–10000 successful reads before retiring a process. |

Use a context manager or explicitly call `close()` to drain work and join
workers. `close(cancel_pending=True)` cancels queued tasks. A running request
retains the broker's MCP deadlines. Timing out a caller's `result()` wait
does not cancel its GET. Avoid waiting on pool tasks from completion callbacks.

Each worker is pinned to one exact origin. Changing origins retires the
process. Every dispatch must receive a successful `dashdom_close_session`
for the expected session before publishing a result. Failed tasks retire
their worker. `stats()` reports counts without URLs or page contents.
The process may persist across tasks. For process isolation per request
use the [disposable worker](../isolation/DISPOSABLE.md).

Native private-address and DNS checks stay enabled. Optional operator
`allowed_origins` further restricts admission. Every redirect must remain
on the initial origin, even if the pool allows a second origin. Use ASCII
DNS labels, including punycode when needed, or canonical IP literals.

## Resource policies

Set `policy` to `windows-job`, `linux-sandbox` or `macos-limits` on a
supported host. The existing worker launchers enforce their
[per-process budgets](../isolation/README.md). `cpu_seconds` is cumulative
over the worker lifetime. `memory_mib` limits Windows committed memory or
Linux address space. A requested policy must succeed before a read.

With a Windows Job or Linux sandbox, `retire_mib` can release a worker
after a successful read when its peak commit or Linux RSS reaches the
threshold. This optional post-read check supplements the OS limit.
Without an explicit policy the pool sets no OS resource limits.

## Commands

Append `.exe` on Windows. The first command runs small loopback fixtures.
The second illustrates the CLI for authorized public URLs. It emits one
JSON row per URL in input order and writes counters to stderr. A failed
read returns a nonzero exit code. Keep sensitive URLs out of shell history.

```sh
python -B integrations/clients/test_read_pool.py --dashdom target/release/dashdom
python -B integrations/clients/read_pool.py --dashdom target/release/dashdom \
  --workers 2 --per-origin 1 --allow-origin https://example.org \
  --selector h1 https://example.org/ https://example.org/news
```
