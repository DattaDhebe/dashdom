# Local web API comparison

These tests compare exact local observations on successive development
builds. Each row links to the build and browser versions in its report.
The results do not measure website compatibility.

| Feature | DashDOM | Passed by all four engines |
| --- | ---: | ---: |
| [MutationObserver and Response](after.json) | 16/16 | 16/16 |
| [Custom elements](components.json) | 8/8 | 7/8 |
| [Storage, UTF-8 and response readers](data-after.json) | 24/24 | 24/24 |
| [Single-page navigation](history.json) | 8/8 | 8/8 |
| [In-memory IndexedDB](indexed.json) | 8/8 | 8/8 |
| [Locale identifiers](locale-after.json) | 10/10 | 10/10 |

Module resolution and pinned Web Platform Tests have separate inputs
and counting methods. Their results appear below.

DashDOM passed all 74 local cases. The four engines agreed on 73.
The [matched Windows trials](cost/) measured several sets of changes
separately. The first set took longer on both schedules and used 124 KiB
more sampled private memory. In the later [real-time API trial](cost/#event-streams-workers-and-sockets),
both timing intervals included zero change.

## Definition timing

A page can register a `whenDefined()` handler before the matching class
exists. When the class is registered, the browser runs upgrade callbacks
synchronously. The waiting handler runs after `define()` returns but before
the promise jobs those callbacks scheduled.

Four additional [local cases](../../../benchmarks/compat/definition_cases.py)
tested that order on two Windows GNU development builds. They are separate
from the 74 historical tests. The older HTML replacement difference remains.

| Case | [388e558](definition-before.json) | [7f672c9](definition-after.json) | Chrome, Edge and Firefox in both runs |
| --- | --- | --- | --- |
| Constructor and connection jobs | Mismatch | Pass | Pass |
| Multiple handlers and attribute changes | Mismatch | Pass | Pass |
| Nested element registration | Mismatch | Pass | Pass |
| No existing element | Pass | Pass | Pass |

[Before](https://github.com/DattaDhebe/dashdom/commit/388e558e92e8c0852d56dfcdab720357500e2d98) and
[after](https://github.com/DattaDhebe/dashdom/commit/7f672c9feed3e4126a51652107e76c6f97f3f0a7) used
the same four documents. Each engine loaded each document twice, with
scripts disabled and enabled. Chrome for Testing 159.0.8154.112, Edge
159.0.4402.78 and Playwright Firefox 162.0.1 returned the expected arrays
in both trials. These reports record pass or mismatch against the full
array. The comparisons exercise local behavior only.

```sh
python -B benchmarks/compat/web_api.py --suite definition --compare docs/results/web-api/definition-before.json docs/results/web-api/definition-after.json
```

## MutationObserver and Response

The original engine matched **0 of 16** expected answers. The updated
engine matched **16 of 16**. Chrome for Testing 159.0.8154.112, Edge
159.0.4402.78 and Playwright Firefox 162.0.1 matched all 16 in both runs.

| Local workflow | [Before](before.json) | [After](after.json) |
| --- | ---: | ---: |
| MutationObserver delivery and records | 0/8 | 8/8 |
| Response construction, reading and cloning | 0/8 | 8/8 |

Each case loads the same local bytes once with scripts disabled and
once with scripts enabled. The output must be absent without scripts.
The second load must produce exactly one matching observation with no
extra requests. See the [fixture guide](../../../benchmarks/compat/WEB_API.md)
for the complete assertions and commands.

Both runs used Windows GNU development builds. The original binary was
the [optimized 5c0e7ed build](../engine-5c0e7ed/). The new binary was a
debug build of `c1d2bdaf364e99d05aaa716275ebd3f67a8b0746`. Both still report
1.4.0. Use the SHA-256 in each report to distinguish them. These tests
compare behavior only. Build modes and CPU load differ.

The cases cover a selected API subset. No public sites were contacted.
These results give zero credit toward the 300-workflow public study.
This first comparison omits streams, binary response readers, transient
observation of removed subtrees and exact record ordering for grouped moves.

Verify the two reports offline with Python 3.11 or later from the root.

    python -B benchmarks/compat/web_api.py --compare docs/results/web-api/before.json docs/results/web-api/after.json

## Module resolution

The [module comparison](../../../benchmarks/compat/IMPORT_META.md)
runs separately from the 16 cases above. It checks 11 values on a single
page, including import maps, detached calls, nested scopes, a redirect,
query strings and fragments. On the [earlier debug build](module-before.json),
the module loaded but the page could not produce the expected values.
On [ee2a927](module-after.json), DashDOM matched the expected values
alongside the same Chrome, Edge and Firefox builds.

The server counted one GET for the script-off control. With JavaScript
enabled, each engine made three GETs for the page, module entry and
redirect target. None of the resolved assets were requested.
The reports include request traces and failed checks. They omit raw
URLs containing the temporary loopback port.

The two Windows GNU debug binaries identify the engine sources
`c1d2bdaf364e99d05aaa716275ebd3f67a8b0746` and
`ee2a927f8a6d2d2ae67b2b1edc15e398bc952d7d`.

## Custom elements

The [declarative Shadow DOM comparison](../declarative-shadow/) adds 12
separate checks of server-provided markup and a Lit click workflow.
The [slot notification comparison](../slot-events/) adds 16 checks
of changes after setup. Both studies preserve the historical results below.

The [eight lifecycle cases](components.json) ran on the Windows GNU debug
build from `f5cd8a4` and the same reference browsers. DashDOM and Firefox
matched all eight expected arrays. Chrome and Edge matched seven.
The four browsers agreed on **7 of 8** cases.

In `component-html`, the page sets `innerHTML` twice, appends another
element and clears the container. The callback log uses `new` for a
constructor, `in` for connection and `out` for disconnection.

| Engines | Callbacks in order |
| --- | --- |
| DashDOM, Firefox | `new in out new in new in out out` |
| Chrome, Edge | `new in new in out new in out out` |

The [fixture](../../../benchmarks/compat/component_cases.py) expects the
first sequence. The saved report retains the two mismatches and the
combined run exits unsuccessfully. Neither sequence changes the public
website count. Run the [comparison](../../../benchmarks/compat/WEB_API.md)
with `--suite components` to reproduce the check.

## Storage, encoding and buffered response readers

The [24 selected workflows](../../../benchmarks/compat/data_cases.py)
exercise the new operations. The Windows GNU debug build from `f5cd8a4`
matched none of the complete answers. Build `b75a379` matched all 24.
Chrome, Edge and Firefox returned the expected answers on both runs.
The two builds report the same CLI version. Their executable and fixture
digests are in the reports.

| Local workflow | [f5cd8a4](data-before.json) | [b75a379](data-after.json) | Each reference |
| --- | ---: | ---: | ---: |
| Web Storage properties and methods | 0/8 | 8/8 | 8/8 |
| UTF-8 encoding and incremental decoding | 0/8 | 8/8 | 8/8 |
| Default readers for buffered text | 0/8 | 8/8 | 8/8 |

The storage checks mix property access with method calls. The earlier
build already supported several methods in isolation. The stream tests
use text constructed on the page and say nothing about network latency.
Recheck the two reports offline with Python 3.11 or later.

    python -B benchmarks/compat/web_api.py --suite data --compare docs/results/web-api/data-before.json docs/results/web-api/data-after.json

### Upstream Encoding tests

The same updated executable passed [17 of 17 tests](wpt-encoding.json)
alongside all three references. The runner verifies three complete
[Web Platform Tests files](https://github.com/web-platform-tests/wpt/tree/5967c3ce7f835c31e52b70f2e44d758095873353/encoding)
and evaluates them in window documents with a small synchronous assertion
adapter. The [reproduction steps](../../../benchmarks/compat/WEB_API.md#pinned-encoding-api-tests)
list the exact inputs. The result covers surrogate handling and decoder
arguments, including detaching an input buffer. It excludes other
encodings, workers and the rest of the upstream suite.

## Single-page navigation

All four engines passed [eight history cases](history.json) on the
comparison with Windows GNU debug build `4de94ec`. The checks include
wrapping prototype methods, reusing active state, recovering after a
rejected write, traversing entries and changing a nested fragment.
The [fixtures](../../../benchmarks/compat/history_cases.py) listen before
traversal. DashDOM still delivers events synchronously. They check the
stored scroll preference without testing a visual position.

## In-memory IndexedDB

All four engines passed [eight database cases](indexed.json) on the
comparison with Windows GNU debug build `9ca7778`. Each
[fixture](../../../benchmarks/compat/indexed_cases.py) uses a separate
database. The cases cover upgrade ordering, auto-generated keys, record
copies, read-modify-write, duplicate keys, rollback, blocked deletion
and invalid requests. The [implementation limits](../../SPEC.md#indexeddb-in-a-browser-session)
include in-memory storage, JSON records, serialized transactions and
separate origins. No disk persistence or cross-tab coordination was tested.

## Locale identifiers

The [earlier Windows GNU debug build](locale-before.json) at `807c1f5`
matched **0 of 10** answers. The [updated build](locale-after.json)
at `5d78b9e` matched **10 of 10**. Chrome for Testing 159.0.8154.112,
Edge 159.0.4402.78 and Playwright Firefox 162.0.1 matched all ten in
both trials. DashDOM reports 1.4.0 for both development builds, so use
the executable SHA-256 and suite hashes in the reports to identify them.

The [fixtures](../../../benchmarks/compat/locale_cases.py) check canonical
tags, duplicate removal, aliases, option overrides, errors and likely
subtags. Each document must produce the expected value with scripts
enabled and no value with scripts disabled. These checks cover the
[locale subset](../../SPEC.md#locale-identifiers) on local pages.
They give no credit toward the public website study.

The [optimized build comparison](cost/#locale-support) recorded a
501.5 KiB larger executable and 760 KiB higher peak sampled private
memory. Both paired timing intervals included zero change.

Replay the two reports offline from the repository root.

```sh
python -B benchmarks/compat/web_api.py --suite locale --compare \
  docs/results/web-api/locale-before.json docs/results/web-api/locale-after.json
```

## WebSocket text messages

The [loopback departures board](../../../benchmarks/compat/web_socket.py)
requests two updates over a single connection. The server checks the
origin, request path, handshake and masked messages. The page receives
`Café Central 08:12` and `東京 08:47`, then observes a clean close with
code 1000 and reason `complete`. The server independently checks the
client's close acknowledgment.

| Windows build | Scripts off | Upgrade | Both replies and close |
| --- | --- | --- | --- |
| [DashDOM before](socket-before.json) | Page only | Missing | Failed |
| [DashDOM after](socket-after.json) | Page only | Passed | Passed |
| Chrome for Testing 159.0.8154.112 | Page only | Passed | Passed |
| Edge 159.0.4402.78 | Page only | Passed | Passed |
| Playwright Firefox 162.0.1 | Page only | Passed | Passed |

The baseline is the Windows GNU debug build from `09ccbe8` used in the
[worker test](worker-after.json). The candidate includes the WebSocket
client. Each report includes the executable and fixture SHA-256 digests.
The same three reference versions passed before and after the change.
This is one local `ws` comparison. It covers neither a TLS deployment
nor public website workflows. It adds no cases to the local API table.

See [limits](../../SPEC.md#websocket-text-messages) and
[reproduction instructions](../../../benchmarks/compat/WEB_API.md#websocket-text-messages).

## Dedicated workers

The [local route planner](../../../benchmarks/compat/dedicated_worker.py)
sends its first query before the worker announces it is ready. The
worker replies from a promise callback and increments a counter on
each request. Both sides change their copies after sending. The test
checks the worker name, URL path, global scope, absence of a document,
reply order and the values at the time of each send.

| Windows build | Scripts off | Scripts on | Ordered replies |
| --- | --- | --- | --- |
| [DashDOM before](worker-before.json) | Page only | Page only | Failed |
| [DashDOM after](worker-after.json) | Page only | Page and worker | Passed |
| Chrome for Testing 159.0.8154.112 | Page only | Page and worker | Passed |
| Edge 159.0.4402.78 | Page only | Page and worker | Passed |
| Playwright Firefox 162.0.1 | Page only | Page and worker | Passed |

Both reports use the same fixture and reference versions. The baseline
is the Windows GNU debug executable from `e8127a8` used in the
[event stream result](sse-after.json). The candidate is a debug build
with dedicated workers enabled. The version string still names the
last release. Each file identifies the executable by SHA-256.

This single loopback test is separate from the local API table and
contributes zero public website passes. See the [worker limits](../../SPEC.md#dedicated-workers)
and [reproduction instructions](../../../benchmarks/compat/WEB_API.md#dedicated-workers).

## Server-sent events

The [streaming fixture](../../../benchmarks/compat/event_stream.py)
keeps the HTTP response open until the browser reads the answer.
The original DashDOM build requested the HTML alone. The updated build,
Chrome for Testing 159.0.8154.112, Edge 159.0.4402.78 and Playwright
Firefox 162.0.1 each received both messages before the server ended the
stream. Each made one document GET and one subscription GET. With scripts
disabled, all four requested only the document and saw the pending state.

| Engine | [Before](sse-before.json) | [After](sse-after.json) |
| --- | --- | --- |
| DashDOM | No subscription | Both messages before EOF |
| Chrome, Edge and Firefox | Both messages before EOF | Both messages before EOF |

The test checks the open event, connection states, a named event, a
UTF-8 multiline message, the retained event ID and origin, and closing
from the message handler. It runs separately from the local API table.
The baseline used an optimized Windows GNU build of `5d78b9e`. The
candidate used a Windows GNU debug build containing the EventSource
changes. The reports identify the executables by SHA-256. This compares
behavior only and gives no public website credit.

See [limits](../../SPEC.md#server-sent-events) and
[reproduction instructions](../../../benchmarks/compat/WEB_API.md#server-sent-events).
