# When a component's content changes

[DashDOM 3461e04](https://github.com/DattaDhebe/dashdom/commit/3461e046efdf5a4bb501ca62b0442a5b467ba586)
passed **16 of 16** local slot notification checks, up from 0 on
[c5110e6](../declarative-shadow/). One page starts with a departure
board that says **Waiting**. A script inserts a train into a named slot.
The component receives one `slotchange` event and updates its heading
to **G24 to Kyoto**.

## Browser checks

| Engine | [Before](before.json) | [After](after.json) |
| --- | ---: | ---: |
| DashDOM | 0/16 | 16/16 |
| Chrome 159.0.8154.112 | 16/16 | 16/16 |
| Edge 159.0.4402.78 | 16/16 | 16/16 |
| Playwright Firefox 162.0.1 | 16/16 | 16/16 |

The [16 pages](../../../benchmarks/compat/slot_cases.py) run with scripts
disabled first. Each must make one request and leave the result absent.
With scripts enabled it must make one request and produce the exact
expected array. Both reports pin the same ordered page and expectation
digest. All 16 original failures were content mismatches.

- Changing an assigned child, its slot name or the first matching slot
  updates the receiving component. Moving an occupied wrapper also
  signals a change.
- Changes are delivered in order, once per slot per batch, after mutation
  observers. A listener can start a second batch.
- A notification bubbles to the shadow root. Listeners on the outer host
  and document receive nothing. A direct fallback edit matters when the
  slot has no assigned content.

The [implementation](../../../src/document/slots.rs) compares node IDs
before and after an edit. [The page runtime](../../../src/web.js) shares
one microtask with mutation observers. See the [DOM notification rules](https://dom.spec.whatwg.org/#signaling-slot-change)
and [supported features](../../SPEC.md#declarative-shadow-dom).
The study covers script edits after setup. Manual assignment and the
timing of initial parser notifications remain outside its scope. These
local checks contribute no credit to the [public workflow study](../web-reads/).

## Regression checks

- The new build retained [12/12 declarative cases](declarative.json).
  In the [Lit 3.3.3 workflow](lit-current.json), an MCP click on **Add seat**
  changed the count from one to two. Chrome also passed.
- [64/64 public MCP checks](mcp.json) passed across eight URLs with four
  rounds of Markdown and selector reads.
- [987/987 URL cases](url.json) passed with zero skips.
- [116/117 Playwright operations](playwright.json) passed in both Python
  and Node.js. The existing `read.all` restriction on the fixture's
  `data-code` attribute remains.
- The [v1.0.0 client check](legacy.json) passed with 22 tool schemas and
  11 loopback requests.

## Timing and memory

We tested two optimized Windows x64 builds on 1 January 2027. Both
report 2.1.1, so use the executable hashes in the reports to identify
them. They differ from the [published package](../v2.1.1/).
The machine was shared with a long-running stability trial.

| Build | Median per 20 tasks | P95 | Highest private memory sample |
| --- | ---: | ---: | ---: |
| c5110e6 | 116.57 ms | 220.32 ms | 9.05 MiB |
| 3461e04 | 118.61 ms | 226.42 ms | 8.82 MiB |

The [timing comparison](paired.json) used resident workers. Each build
ran two schedules of 40 timed rounds and a separate memory pass with
1,600 samples. For each pair we divided the newer time by the earlier
time. The median ratio was 0.980 in one schedule (95% bootstrap interval
0.922 to 1.046) and 1.030 in the other (1.009 to 1.054). The latter
suggests a slowdown of about 3%. Machine load varied between studies.
Use the [paired observations](paired.jsonl.gz) for comparisons within
this run. These are general automation tasks.

### 500 simultaneous scripted tabs

The first attempt **exceeded the 1,024 MiB budget** when all 500 pages
opened. The harness stopped before the interaction checks and reaped all
20 workers. We then ran both builds in both orders with the same budget.

| Run in chronological order | Build | Startup working set | Highest sample | Outcome |
| --- | --- | ---: | ---: | --- |
| [Initial](first-500.json) | 3461e04 | 421.0 MiB | 1,033.4 MiB | Stopped at open |
| [First pair, earlier build](previous-first.json) | c5110e6 | 164.7 MiB | 966.8 MiB | Passed |
| [First pair, newer build](new-first.json) | 3461e04 | 165.0 MiB | 959.4 MiB | Passed |
| [Second pair, newer build](new-second.json) | 3461e04 | 164.8 MiB | 960.0 MiB | Passed |
| [Second pair, earlier build](previous-second.json) | c5110e6 | 164.8 MiB | 970.2 MiB | Passed |

Each complete trial verified 3,000 calls and 1,500 requests across
20 processes. Samples sum the workers' working sets at seven checkpoints.
That sum can count shared pages more than once and miss peaks between
checkpoints. Startup already differed on the initial attempt. Its cause
remains unknown, so the repeats do not establish a reliable upper bound.

## Reproduce

At the repository root, replay the reports with Python 3.11 or newer.

```sh
d=docs/results/slot-events
python -B benchmarks/compat/web_api.py --suite slots --compare "$d/before.json" "$d/after.json"
python -B benchmarks/compat/test_web_api.py
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B integrations/cdp/matrix/results.py "$d/playwright.json" --require-target
```

For a fresh run, build each revision with the same toolchain and
`cargo build --release --locked --bin dashdom`. Keep both executables.
Use the current scripts with Python Playwright 1.66.1, its Firefox
build, a Chrome executable and installed Edge. Use a different output
path for each revision. The older binary exits nonzero on the slot suite.

```sh
python -B benchmarks/compat/web_api.py --suite slots --dashdom "$DASHDOM" \
  --browser chrome --chrome "$CHROME" --browser edge --browser firefox > cases.json
python -B benchmarks/compat/scale.py --dashdom "$DASHDOM" --javascript \
  --sessions 500 --max-rss-mib 1024 --run > tabs.json
```

On Windows with psutil 7.2.2, run the general benchmark separately with
`python -B scripts/compare_builds.py --baseline BEFORE.exe --candidate AFTER.exe --out NEW.jsonl.gz`.
