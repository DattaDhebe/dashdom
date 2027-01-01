# Scheduling JavaScript work with message channels

DashDOM passed **5/5 local workflows**, up from 1/5. React 18.3.1
used the new ports to schedule work during both client mounting and
hydration. The earlier build already completed the same app journeys
using the timer fallback.

| Windows x64, 1 January 2027 | Control | Round trip | Delayed start | Close | Yield |
| --- | --- | --- | --- | --- | --- |
| [DashDOM 745b171](https://github.com/DattaDhebe/dashdom/commit/745b171434b679c0237eb32bb178a056f9db5179) | Pass | Fail | Fail | Fail | Fail |
| [DashDOM 0cdcfcc](https://github.com/DattaDhebe/dashdom/commit/0cdcfcc7438471dce4d55680b934a3d2424b3dff) | Pass | Pass | Pass | Pass | Pass |
| Chrome 159.0.8154.112 | Pass | Pass | Pass | Pass | Pass |
| Edge 159.0.4402.78 | Pass | Pass | Pass | Pass | Pass |
| Firefox 162.0.1 | Pass | Pass | Pass | Pass | Pass |
| WebKit 27.2 | Pass | Pass | Pass | Pass | Pass |

[Before](before.json) · [After](after.json) · [API limits](../../SPEC.md#message-channels-and-structured-cloning)

The builds report version 2.1.1. Use their executable hashes to
distinguish these development builds from the packaged release.
Chrome and DashDOM use pinned executables. The harness records the
versions of the three other installed reference browsers.

## What each test proves

Each local page must return `Wait` with scripts disabled. With scripts
enabled, the test waits for a ready output and compares the exact
result. Both reads together must issue exactly two document GETs.

- **Control** displays a platform without using a channel.
- **Round trip** changes the original booking immediately after posting.
  A reply must reflect the earlier snapshot. The receiving port can
  change its copy without changing the original.
- **Delayed start** holds two messages until the recipient calls `start()`.
  A queued microtask must run between the two deliveries.
- **Close** checks that posts in either direction after closing cannot
  update a replacement channel's display.
- **Yield** processes one departure per task. A promise must commit
  each update before the next slice runs.

The [MCP regressions](../../../tests/mcp_stdio/channels.rs) also test
the transfer of pending messages, shared buffers, cycles, failure
handling and queue limits. A separate blank-page check found differing
behavior for a message queued **before** the receiver closed. Chrome,
Edge and WebKit dropped it, as DashDOM does. Firefox delivered it. The
five scored cases use the shared behavior above.

## React integration

The [React test](../../../scripts/check_react_channels.py) verifies the
pinned React and ReactDOM archives before serving their production code
over loopback. The page observes the first channel created during React
startup and restores the constructor before ReactDOM loads. Its listener
never starts the port or sends a message. The test checks the existing
train selection, history and fallback journey, then waits for evidence
that React's own null message arrived.

| App startup | [Previous app](react-before.json) | Previous scheduler | [Current app](react-after.json) | Current scheduler |
| --- | --- | --- | --- | --- |
| Client mount | Pass | Channel unavailable | Pass | Message delivered |
| Hydration | Pass | Channel unavailable | Pass | Message delivered |

Each trial observed five GETs and a clean MCP shutdown. These local
checks contribute zero observations to the [public study](../web-reads/).

## Other checks on 0cdcfcc

- [64/64 public MCP reads](mcp.json) passed on eight URLs, with four
  rounds of Markdown and CSS reads. Five URLs are DashDOM documentation.
- [987/987 URL constructor cases](urls.json) and the [v1.0.0 clients](legacy.json)
  passed. The latter checked 22 tool schemas and 11 loopback requests.
- Both [Playwright clients](playwright.json) passed 116/117. The remaining
  `read.all` case requests a protected [data-code attribute](../../../integrations/cdp/matrix/INPUT-STATE.md).
- [500 simultaneous scripted tabs](script-500.json) completed 3,000
  tool calls and 1,500 loopback requests. The largest of seven combined
  working set samples was 959.4 MiB across 20 processes under the
  1,024 MiB budget. Every process exited cleanly. This fixture checks
  tab state and cleanup without using message ports.

The [test branch run](https://github.com/DattaDhebe/dashdom/actions/runs/53132695715)
passed on five platforms. Intel macOS reported a script execution timeout
during the Arabic ordered form replacement case. The application still
enforces the same deadline. The channel cases are independent of that
form interaction.

## Loading cost

QuickJS loads the channel module on first use in a document. The
Windows unit test measured an additional 31 functions, 3,659 code
bytes and 13,242 heap bytes after loading its factory. This counts
module loading before any ports are created. Process memory and the
cost of live messages are separate measurements.

## Timing and private memory

We ran the existing 20-task workload on a shared Windows x64 machine.
Each trial used two schedules of 40 paired rounds per build with startup
excluded. A separate pass sampled private memory at 1,600 task boundaries
per build. We repeated both schedules after the first trial showed a
higher peak for 0cdcfcc.

| Trial | Build | Median per 20 tasks | P95 | Highest private memory sample |
| --- | --- | ---: | ---: | ---: |
| [First](paired.json) | 745b171 | 161.39 ms | 221.26 ms | 9.21 MiB |
| [First](paired.json) | 0cdcfcc | 158.93 ms | 220.17 ms | 10.48 MiB |
| [Repeat](repeat.json) | 745b171 | 178.97 ms | 282.22 ms | 9.03 MiB |
| [Repeat](repeat.json) | 0cdcfcc | 176.92 ms | 318.07 ms | 10.23 MiB |

All four 95% bootstrap intervals for the paired time ratios include 1.
These trials show no clear speed change. **The highest private memory
sample increased in both trials.** One of the two schedules in each
trial produced a sample above 10 MiB on the new build. The individual
measurements are available in the [first recording](paired.jsonl.gz)
and [repeat](repeat.jsonl.gz). Further work is needed to identify why
these peaks rose. This workload is separate from the channel cases
and the combined 500-tab working set.

## Reproduce

Use Python 3.11+ at the repository root. Check published evidence offline.

```sh
python -B scripts/test_message_channels.py
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B integrations/cdp/matrix/results.py docs/results/message-channels/playwright.json --require-target
python -B benchmarks/compat/scale.py --sha256 c2751da1eab8e76f4f51ab90fc8664fc6606c6fa1241e9362224d8e7d81ef939 --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/message-channels/script-500.json
cargo test --locked --lib deferred_channel_bytecode_is_absent -- --nocapture
cargo test --locked --test mcp_stdio channels::
```

Build each linked source revision with
`cargo build --locked --release --bin dashdom` and keep the binaries
separate. Run from the updated checkout with Playwright 1.66.1,
its Firefox and WebKit engines, Microsoft Edge and a Chrome executable.
Set `PACKAGES` to the directory containing `react-18.3.1.tgz` and
`react-dom-18.3.1.tgz` pinned in [the framework harness](../../../scripts/check_frameworks.py).

```sh
python -B scripts/check_message_channels.py --dashdom "$PREVIOUS" --chrome "$CHROME" --output earlier.json
python -B scripts/check_message_channels.py --dashdom "$DASHDOM" --chrome "$CHROME" --output updated.json
python -B scripts/check_message_channels.py --verify earlier.json updated.json
python -B scripts/check_react_channels.py --dashdom "$DASHDOM" --packages "$PACKAGES"
```

The paired verifier expects the published failure pattern and matching
reference versions. Use `--dashdom "$DASHDOM"` alone with
`check_message_channels.py` for a native check. The React test exits 1
on the older build because it requires a delivered scheduler message.
