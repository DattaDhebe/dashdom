# Local web API comparisons

Run from the repository root with Python 3.11 or later. The first command
checks the comparison logic using simulated adapters. The second runs all
16 local documents against a built DashDOM executable.

```sh
python -B benchmarks/compat/test_web_api.py
python -B benchmarks/compat/web_api.py --dashdom target/release/dashdom
python -B benchmarks/compat/web_api.py --suite components --dashdom target/release/dashdom
python -B benchmarks/compat/web_api.py --suite declarative --dashdom target/release/dashdom
python -B benchmarks/compat/web_api.py --suite slots --dashdom target/release/dashdom
python -B benchmarks/compat/web_api.py --suite data --dashdom target/release/dashdom
python -B benchmarks/compat/web_api.py --suite history --dashdom target/release/dashdom
python -B benchmarks/compat/web_api.py --suite indexed --dashdom target/release/dashdom
python -B benchmarks/compat/web_api.py --suite locale --dashdom target/release/dashdom
```

For a paired comparison, install Playwright for Python and its Firefox
build beforehand and provide local Chrome and Edge installations. Append
`.exe` on Windows. Use `--chrome PATH` to select a Chrome for Testing binary.

```sh
python -B benchmarks/compat/web_api.py --dashdom target/release/dashdom \
  --browser chrome --browser edge --browser firefox
```

## What each case checks

The default suite covers observers and responses. Use `--suite components`
for eight independent [custom element cases](component_cases.py) covering
registration, constructors, upgrades, attributes, fragments, shadow roots,
templates and HTML replacement. Chrome and Edge can report a different
callback order during replacement. The runner counts that difference
as a mismatch and exits with an error even if DashDOM passes.

Use `--suite declarative` for [12 initial HTML cases](declarative_shadow_cases.py).
They exercise nested roots, closed root boundaries, named slots, script
upgrades and the first matching call to `attachShadow`. The harness
checks the same bytes with and without JavaScript. A separate
[Lit workflow](../../docs/results/declarative-shadow/) uses the MCP
client to click a slotted button and read the component's answer.

Use `--suite slots` for [16 slot notification cases](slot_cases.py).
The pages record which nodes changed, when listeners ran relative to
observers and promises, and how far notifications bubbled. The
[before and after reports](../../docs/results/slot-events/) use the
same case order and expected output in each browser.

Use `--suite definition` for [four separate checks](definition_cases.py)
of promise ordering when a class is registered. The checks cover a
pending handler, multiple waiting handlers with observed attributes,
a nested definition and a registry with no matching nodes. Compare two
reports with `--suite definition --compare BEFORE.json AFTER.json`.

The [data suite](data_cases.py) adds eight cases in each of three groups.
Use `--suite data` for both the browser run and the offline comparison.

| Group | Behaviors |
| --- | --- |
| Web Storage | Named access, keys, prototype collisions, descriptors, JSON, string conversion, receiver checks and missing arguments |
| UTF-8 | Multibyte text, partial writes, surrogate replacement, byte ranges, split characters, two leading byte-order marks and invalid sequences |
| Buffered streams | Reader locks, byte chunks, clone independence, cancellation, resuming at a character boundary, empty bodies, release and queued reads |

The [history suite](history_cases.py) uses `--suite history` to check
router wrappers, live state, rejected writes, typed events, Back and
Forward, nested fragments and scroll preferences. It creates its own
same-document entries and subscribes before requesting a traversal.
The checks accept either synchronous or asynchronous event delivery.

Use `--suite indexed` to check [IndexedDB transactions](indexed_cases.py).
Each local document opens its own database. The checks cover upgrades,
key generation, reads and writes, error handling, rollback and blocked deletion.

Use `--suite locale` for [ten Intl identifier cases](locale_cases.py).
These check tag casing, array priority and holes, language aliases,
extension ordering, option overrides, getters, invalid input, receiver
checks and likely subtags. The examples include Traditional Chinese,
Serbian, Hindi and Arabic. Every case supplies its own tags, so the
worker's operating system language cannot determine the expected result.
The suite does not test date or number formatting.

Each [fixture](web_api_cases.py) creates a single JSON array from the
observed values. The expected array stays outside the served HTML.

| Group | Behaviors |
| --- | --- |
| MutationObserver | Batched insertion and removal with sibling identity, attribute filters and prior values, text and comment changes, synchronous record draining, disconnect and re-registration, invalid observation options, callbacks that queue another mutation, document subtree observation |
| Response | Immediate `bodyUsed`, independent clones, repeated and failed reads, null versus empty bodies, `Response.json()`, URL-encoded data snapshots and invalid status combinations |

The [runner](web_api.py) serves inline HTML over loopback. It uses fresh
script-off and script-on reads of identical bytes with no external assets.
Each phase requires one document request. The initial read must lack
`output#done`. The scripted read waits up to four seconds for this element
and requires exactly one complete, case-sensitive answer after whitespace
normalization. A timeout, second request or unavailable requested browser
fails the case.

The JSON report binds the executable and the entire fixture suite with
SHA-256 hashes. It records versions and per-engine outcomes. A nonzero exit
code indicates a failure. `verified_by_all` counts cases passing in DashDOM
and every selected reference. It is null for a solo run.
`verified_by_all_four` requires Chrome, Edge and Firefox to be selected.

Save standard output as JSON for each of two builds. Check the results
offline from the repository root with the same suite revision.

```sh
python -B benchmarks/compat/web_api.py --compare before.json after.json
```

The comparison requires distinct executable digests, identical ordered
fixtures, the same reference versions and passing reference observations
in both reports. It checks each summary against its case rows and lists
gains and regressions. Any outstanding case produces a nonzero exit.
The command checks report consistency. It cannot establish how a binary
was built or confirm when an observation was made.

These are focused local API checks. They contribute zero public website
passes. They do not exercise network fetches, live streaming, binary
response bodies or the full set of DOM mutation algorithms.

### WebSocket text messages

The [socket fixture](web_socket.py) serves one loopback document. With
scripting off it expects only the page GET. With scripting on the server
requires a single upgrade at the expected URL with the document's
origin. It checks two masked client messages, returns two Unicode
replies and requires a masked close acknowledgment. A clean close
in the DOM and an acknowledgment on the wire must both be present.

```sh
python -B benchmarks/compat/web_socket.py --dashdom target/release/dashdom \
  --browser chrome --browser edge --browser firefox
python -B benchmarks/compat/test_web_socket.py
cargo test --test abort web_socket::
```

The [paired reports](../../docs/results/web-api/#websocket-text-messages)
compare one local text workflow. The native tests also cover rejected
upgrades, cancellation, ping/pong and a client-initiated close.

### Dedicated workers

The [worker fixture](dedicated_worker.py) serves one document on loopback.
With JavaScript disabled the result must stay pending and the document
must be the only GET. With scripting enabled, the browser must also
fetch the classic worker once. The page sends a message before receiving
the startup reply and another after the worker answers. Both sides change
the original objects immediately after posting. The replies must retain
the original values, types and sequence numbers.

```sh
python -B benchmarks/compat/dedicated_worker.py --dashdom target/release/dashdom \
  --browser chrome --browser edge --browser firefox
python -B benchmarks/compat/test_dedicated_worker.py
```

The [paired reports](../../docs/results/web-api/#dedicated-workers) cover
one local workflow. Run `cargo test --test abort worker::` for the
separate cancellation, policy and failure checks.

### Server-sent events

The [event stream runner](event_stream.py) hosts the same loopback
document and HTTP chunks for each engine. With JavaScript off it expects
one document GET and a pending answer. With JavaScript on it permits
exactly one additional GET. The handler keeps the stream open until the
browser reads the result. The check fails on a retry, early EOF, a missing
message or an incorrect payload. To repeat the four-engine check, run

```sh
python -B benchmarks/compat/event_stream.py --dashdom target/release/dashdom \
  --browser chrome --browser edge --browser firefox
python -B benchmarks/compat/test_event_stream.py
```

The second command verifies the saved evidence and failure conditions
without launching a browser. It compares each build's request sequence
and checks that the three reference versions and fixture digest agree.

### Pinned Encoding API tests

The runner replays three complete files from the same [Web Platform Tests revision](https://github.com/web-platform-tests/wpt/tree/5967c3ce7f835c31e52b70f2e44d758095873353/encoding)
as the URL checks. It covers 17 synchronous window tests for UTF-8 surrogate
handling, empty inputs, decoder flushing and a buffer detached by
`ArrayBuffer.transfer()` during argument conversion. Worker execution and
the rest of the Encoding suite are outside this sample. It earns no public
website compatibility credit.

Fetch the inputs before the offline run. In a POSIX shell from the project root, run

```sh
rev=5967c3ce7f835c31e52b70f2e44d758095873353
inputs="${RUNNER_TEMP:-target}/wpt-encoding"
mkdir -p "$inputs"
for file in api-surrogates-utf8.any.js textencoder-utf16-surrogates.any.js textdecoder-arguments.any.js
do
  curl --fail --location --silent --show-error --retry 3 \
    "https://raw.githubusercontent.com/web-platform-tests/wpt/$rev/encoding/$file" \
    -o "$inputs/$file" || exit 1
done
python -B benchmarks/compat/wpt_encoding.py "$inputs" --dashdom target/release/dashdom
```

Append `--browser chrome --browser edge --browser firefox` for all three
installed references. The runner verifies the three SHA-256 digests before
launch. It serves one page per file locally, requires one GET with scripts
disabled and one with scripts enabled, and checks every upstream test name
in order. A missing result, extra request or failed case in any selected
engine gives a nonzero exit status. The JSON report numbers tests from one
within each file.
