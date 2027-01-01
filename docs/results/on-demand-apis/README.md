# Loading three browser APIs on demand

When a page skips IndexedDB, WebSocket and localized date formatting,
DashDOM now avoids loading their functions into that page's QuickJS
runtime. Across two pairs of 500-tab trials, peak working set samples
fell by **35.1 and 54.8 MiB**. The ten-tab comparison below separately
measures private memory.

[Earlier build 3461e04](https://github.com/DattaDhebe/dashdom/commit/3461e046efdf5a4bb501ca62b0442a5b467ba586) ·
[On-demand build ec47cb7](https://github.com/DattaDhebe/dashdom/commit/ec47cb7a631cdf02421420d0515060c07eef345b) ·
[Runtime architecture](../../ARCHITECTURE.md#javascript-startup)

## 500 scripted tabs

![Working sets across seven checkpoints, with two runs per build. Both builds peaked at revisit.](tabs.svg)

We ran the same 500-tab test on Windows x64 in both launch orders.
Each trial started 20 processes with 25 tabs each. The server waited for
all 500 requests before releasing the initial pages. The driver verified
each tab through a click, revisit, close, reopen and final release. All
four trials completed 3,000 tool calls and 1,500 verified requests each.
All workers exited cleanly.

| Execution order | Build | Startup | First open | Peak at revisit |
| --- | --- | ---: | ---: | ---: |
| [1](previous-first.json) | Earlier | 165.11 MiB | 859.62 MiB | 959.05 MiB |
| [2](new-first.json) | On demand | 164.93 MiB | 803.84 MiB | 923.96 MiB |
| [3](new-second.json) | On demand | 164.52 MiB | 810.52 MiB | 911.64 MiB |
| [4](previous-second.json) | Earlier | 165.65 MiB | 844.65 MiB | 966.46 MiB |

The harness summed worker working sets at seven checkpoints. The totals
can count shared pages more than once and miss short peaks. At the highest
sample, the on-demand build used 3.7% less in the first pair and 5.7%
less in the second. Two pairs cannot establish a general savings rate.

All four stayed below 1,024 MiB. In a [prior run](../slot-events/first-500.json)
the earlier executable used 421.0 MiB at startup and exceeded the budget
at first open. We retained that failure in its [original report](../slot-events/#500-simultaneous-scripted-tabs).
The startup spike did not recur here. Its cause remains unknown.

## Private memory with ten tabs

We compared 30 pairs of fresh processes in each trial, alternating
which build ran first. Each process opened ten scripted pages together
against a loopback server, then completed the same six lifecycle checks
per tab. Each large page had 1,000 additional divs with a span inside
each. Every span had to be present before the page could become ready.
Each build passed all 7,200 checks and 3,600 requests over four trials.

The first two columns of measurements are median process private memory
at the tenth verified open. The savings column is the median of the
30 differences within pairs. Each interval is a separate 95% bootstrap
interval for its trial.

| Trial | Earlier | On demand | Paired savings | 95% interval |
| --- | ---: | ---: | ---: | ---: |
| [Standard](standard/report.json) | 18.051 MiB | 17.479 MiB | 0.656 MiB | 0.232 to 1.062 MiB |
| [Standard repeat](standard-repeat/report.json) | 18.215 MiB | 17.512 MiB | 0.824 MiB | 0.412 to 1.197 MiB |
| [Large](dense/report.json) | 35.115 MiB | 33.674 MiB | 1.359 MiB | 1.078 to 1.777 MiB |
| [Large repeat](dense-repeat/report.json) | 34.914 MiB | 33.789 MiB | 1.146 MiB | 0.625 to 1.512 MiB |

To separate startup costs, we also measured the increase from the point
when all ten requests were waiting until the tenth reply. Median paired
savings on that increase were 0.832, 0.773, 1.305 and 0.906 MiB respectively.
All four intervals for that measure were above zero. Each interval for
opening time included zero.

| Raw records | Earlier median | On-demand median | 95% interval for paired time saved |
| --- | ---: | ---: | ---: |
| [Standard](standard/opens.jsonl) | 42.97 ms | 43.13 ms | −2.55 to 2.08 ms |
| [Standard repeat](standard-repeat/opens.jsonl) | 41.06 ms | 39.78 ms | −3.79 to 2.83 ms |
| [Large](dense/opens.jsonl) | 79.09 ms | 82.69 ms | −4.86 to 3.16 ms |
| [Large repeat](dense-repeat/opens.jsonl) | 78.06 ms | 75.21 ms | −1.76 to 4.46 ms |

## General automation timing

In a [separate 20-task workload](paired.json), two resident workers ran
80 timed rounds per build. A separate memory pass sampled private memory
1,600 times per build. [Raw observations](paired.jsonl.gz) are included.

| Build | Median per 20 tasks | P95 | Highest private memory sample |
| --- | ---: | ---: | ---: |
| Earlier | 72.30 ms | 93.48 ms | 9.16 MiB |
| On demand | 70.55 ms | 91.37 ms | 8.84 MiB |

The median paired ratio of on-demand time to earlier time was 0.959
in one schedule and 0.999 in the other. Their 95% bootstrap intervals
were 0.90794 to 0.99998 and 0.92823 to 1.01425. The first barely
excluded 1 and the second included it. A consistent speedup remains
unproven. The 50 ms and 5 MiB targets remain unmet.

## First access and compatibility

The [installer](../../../src/script.rs) compiles the browser modules
once per process. Each page loads the core and keeps its own private
loaders. The [bindings](../../../src/web.js) load each optional module
synchronously on first use. A page using all three still incurs the
cost. The memory trials above measure pages that skip them.

A test counts private module loads during setup, global property
enumeration and repeated reads. A separate Windows debug run measured
QuickJS heap growth when loading each module alone after the core,
before the factory creates its classes. These numbers describe different
fresh runtimes. They cannot be added to predict process savings.

| Module | Functions | Code bytes | Additional QuickJS heap estimate |
| --- | ---: | ---: | ---: |
| IndexedDB | 106 | 7,377 | 44,567 bytes |
| WebSocket | 23 | 2,667 | 20,659 bytes |
| Date formatting | 31 | 6,635 | 33,206 bytes |

The [database and socket tests](../../../tests/mcp_stdio/indexed.rs)
and [date tests](../../../tests/mcp_stdio/date_time.rs) cover first access
inside a promise, later transactions, constructor identity and page
overrides. One observable change is that the lazy properties have
accessor descriptors. For example, reading `window.WebSocket` returns
the constructor, while `Object.getOwnPropertyDescriptor(window, "WebSocket").value`
is now undefined.

- DashDOM, Chrome, Edge and Firefox each passed all eight IndexedDB pages
  [before](indexed-before.json) and [after](indexed-after.json). They
  completed the same WebSocket handshake, two text exchanges and close
  in the [earlier](socket-before.json) and [on-demand](socket-after.json) runs.
- All four browsers and WebKit passed all five date tasks
  [before](dates-before.json) and [after](dates-after.json).
- The new build passed [64/64 public MCP reads](mcp.json),
  [987/987 URL cases](url.json) and the [v1.0 client contract](legacy.json).
  Both [Playwright clients](playwright.json) passed 116/117 operations.
  The existing restriction on `data-code` in `read.all` remains.

The public MCP checks repeat Markdown and selector reads on eight URLs.
These results do not establish general website workflow coverage.

## Reproduce

We used optimized Windows GNU x64 builds on 1 January 2027 on a shared
machine with an active stability trial. Both executables report 2.1.1.
Their SHA-256 hashes distinguish them from each other and from the
[distributed package](../v2.1.1/).

Replay the saved reports from the repository root with Python 3.11+.

```sh
python -B scripts/render_deferred.py --check
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_web_api.py
python -B benchmarks/compat/test_web_socket.py
python -B benchmarks/compat/test_mcp_reads.py
python -B integrations/cdp/matrix/results.py docs/results/on-demand-apis/playwright.json --require-target
cargo test --lib --locked deferred_ -- --nocapture
```

Build both revisions with `cargo build --release --locked --bin dashdom`
and keep their executables separate. For new measurements use fresh output
paths. Run the [startup comparison](../../../benchmarks/compat/STARTUP.md)
on Windows with psutil 7.2.2, leaving `TOKIO_WORKER_THREADS` unset.
Repeat each startup command once and run the scale command in the order
earlier, on demand, on demand, earlier.

```sh
python -B scripts/compare_startup.py --baseline BEFORE.exe --candidate AFTER.exe --pairs 30 --out standard
python -B scripts/compare_startup.py --baseline BEFORE.exe --candidate AFTER.exe --pairs 30 --dense --out dense
python -B scripts/compare_builds.py --baseline BEFORE.exe --candidate AFTER.exe --out tasks.jsonl.gz
python -B benchmarks/compat/scale.py --dashdom BINARY.exe --javascript --sessions 500 --max-rss-mib 1024 --run
```

For the local API checks, use Python Playwright 1.66.1 with Firefox and
WebKit installed, an installed Edge and the path to Chrome.

```sh
python -B benchmarks/compat/web_api.py --suite indexed --dashdom BINARY.exe --browser chrome --chrome CHROME.exe --browser edge --browser firefox
python -B benchmarks/compat/web_socket.py --dashdom BINARY.exe --browser chrome --chrome CHROME.exe --browser edge --browser firefox
python -B scripts/check_date_reads.py BINARY.exe --chrome CHROME.exe --all-browsers
```
