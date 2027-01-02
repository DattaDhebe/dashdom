# Can the Lightpanda adapter detect a bad scripted read?

**Eight of eight local controls classified as expected.** On 1 January 2027
the unprivileged Debian Linux x64 guest ran a fresh Lightpanda 1.0.11 MCP
worker per case. Only loopback was available. No public pages or scored
pilot attempts are included. [First attempts](controls.jsonl) ·
[Harness](../../../../benchmarks/compat/lightpanda_control.py)

| Local case | Before | After | Decision |
| --- | --- | --- | --- |
| Inline script | Loading | G24 | Requires scripts |
| Delayed update | Loading | G24 | Requires scripts after waiting |
| External script | Loading | G24 | Requires scripts |
| Initial answer | G24 | G24 | Already present |
| No update | Loading | Loading | Miss |
| Synchronous throw | Loading | G24 | Script error |
| Rejected promise | Loading | G24 | Script error |
| HTTP 403 after setting the value | Loading | G24 | Request error |

The driver parsed the exact source on an empty control page using
`DOMParser` before visiting the fixture. A server recorded the digest of
every response. Only one task HTML request was allowed. The static parse
made no script requests. A mutation observer restarted a 310 ms timer
after changes. The delayed case saw one mutation and returned after 432 ms.
Each record includes a separate interval since the last response.

The MCP `consoleLogs` result was empty for both script failure cases.
The worker's `page_error` log flag distinguished each failure. The HTTP
denial required server evidence. The adapter saves these signals without
copying diagnostic text. An answer alone cannot prove the page worked.

This checks the adapter on fixed, trusted fixtures. It cannot authorize
visits, enforce public network policy or establish that arbitrary pages
have finished all their work. The [ten-task pilot](../pilot/) still needs
reviewed sites and a network broker that enforces the registered limits
for every engine. Until then keep the live rows untested.

## Selenium source control

On 1 January 2027 UTC, Lightpanda 1.0.11 MCP also read the [pinned Selenium
source](https://github.com/SeleniumHQ/selenium/blob/571fe1bdf0eccbfd2100107f70c94f4e44d7d282/common/src/web/simpleTest.html)
in a separate offline Linux x64 guest run. The target contains an inline
script. The [driver](../../../../benchmarks/compat/pilot_lp_source.py)
excludes script text when reading the target, so the static control cannot
count JavaScript source as the answer.

| `#withDocumentWrite` | Expected text | Observed text |
| --- | --- | --- |
| Inert parse | Empty | Empty |
| After both inline writes | with document.write and with document.write again | with document.write and with document.write again |

The [first attempt](selenium.jsonl) records a single page request and
the same SHA-256 for the static input and the served HTML. The observation
window lasted 312 ms, with 313 ms since the final response. These intervals
check the quiet period only. The [DashDOM and Chrome source check](../pilot/v2/source.json)
used the same bytes on Windows. The separate hosts preclude a speed comparison.
This source check earns zero live-site credit.

## Two candidate documents

**6/6 exact before-and-after pairs on 1 January 2027 UTC.** The
[ordered list and nested tree](../pilot/REVIEW.md#three-possible-replacements-from-public-source)
were replayed from two pinned upstream files in one unprivileged
Linux x64 VM with loopback only. The counter proposal was outside
this two-file comparison. Neither deployed site was contacted.

| Source | Original target | After scripts | DashDOM v2.1.1 | Lightpanda 1.0.11 | Chromium 156 |
| --- | --- | --- | --- | --- | --- |
| Ordered list | Three Two | Three Two One | Matched | Matched | Matched |
| Nested tree | Empty | Fish trout salmon Tree Huge sequoia oak Flowering apple tree magnolia | Matched | Matched | Matched |

The [initial partial recording](examples-interrupted.jsonl) contains two
completed reads. The harness counted Chromium's shutdown command as a
read command and stopped. We copied the command list before shutdown,
kept the source digests and expectations fixed, and reran both controls
from the beginning. The [complete record](examples.jsonl) is independent.
The checker rejects incomplete schedules and mismatched observations.

DashDOM used two local responses with identical bytes and switched scripting
off and on through MCP. Lightpanda MCP and Chromium CDP used an inert
`DOMParser` control and a scripted navigation. All three used a fresh
worker per example. The host metadata includes the proposed pilot policy.
These source checks use a 10-second read deadline, collect no comparable
performance samples and earn zero live-site credit. This exercise measures
target text only and cannot establish layout or list numbering behavior.

To reproduce, copy the exact [pinned source bytes](../pilot/REVIEW.md#sha-256-of-the-reviewed-html-bytes)
from existing upstream checkouts to `sources/wpt.live.html` and
`sources/js.cx.html`. Use the unprivileged [Linux guest and pinned
binaries](../protocol-three/) with only loopback, then run the following.

```sh
python3 -B benchmarks/compat/pilot_examples.py --sources sources --host "$HOST_DESCRIPTION" --dashdom "$DASHDOM" --lightpanda "$LIGHTPANDA" --chromium "$CHROME" --out examples-new.jsonl
python3 -B benchmarks/compat/pilot_examples.py --check docs/results/launch/pilot-control/examples.jsonl
python3 -B benchmarks/compat/test_pilot_examples.py -v
```

## Counter source, separate first attempts

On 1 January 2027 UTC, the same disconnected Linux guest ran the
[pinned counter source](../pilot/REVIEW.md#three-possible-replacements-from-public-source).
The target `#spanTarget` starts empty. A microtask sets its text to
`0`. No click is needed or permitted. The first [three observations](counter.jsonl)
yield **0/3 matched controls**. The earlier six checks are unchanged.

| Engine | Before | After | Decision |
| --- | --- | --- | --- |
| DashDOM v2.1.1 | Empty | Empty | Miss |
| Lightpanda 1.0.11 | Empty | 0 | Inputs differed |
| Chromium 156 | Empty | 0 | Inputs differed |

The source links a stylesheet. The loopback server supplied only the
page and the inert control. Both reference browsers made an additional
request that received a denial. The log records the denial without its
URL. Even though both displayed the expected number, the requests prevent
an equivalent comparison. No timing or live-site credit follows.
The [Windows follow-up](../window-ids/) shows why the DashDOM result
was empty and verifies the development fix on the same source bytes.

To repeat on an isolated Linux x64 guest, put the unchanged file from
the pinned upstream revision in `sources/bennadel.github.io.html`. The
driver requires the recorded digest. Use a fresh output path.

```sh
python3 -B benchmarks/compat/pilot_examples.py --counter --sources sources --host "$HOST_DESCRIPTION" --dashdom "$DASHDOM" --lightpanda "$LIGHTPANDA" --chromium "$CHROME" --out counter-new.jsonl
python3 -B benchmarks/compat/pilot_examples.py --check docs/results/launch/pilot-control/counter.jsonl
```

## Measuring the worker separately

On 1 January 2027 UTC the [isolated Linux guest](../protocol-three/)
ran DashDOM v2.1.1, Lightpanda 1.0.11 and Chromium 156.0.8078.79 on
four fixed local pages. The [first recording](workers.jsonl) classified
11 of 12 decisions as expected. DashDOM correctly refused the throwing
page, but the client kept only a generic failure. The [second recording](workers-diagnostics.jsonl)
kept the structured script-error flag before forwarding the MCP reply.
All 12 decisions then matched the expectations. Only three were positive
reads. These checks have zero public-study credit.

| What happened | Expected decision | DashDOM | Lightpanda | Chromium |
| --- | --- | --- | --- | --- |
| An external script changed Loading to G24 | Requires scripts | Pass | Pass | Pass |
| G24 was already in the original HTML | Exclude | Initial match | Initial match | Initial match |
| The page wrote G24 and made a denied request | Exclude | Request mismatch | Request mismatch | Request mismatch |
| The page wrote G24 and threw | Exclude | Script error | Script error | Script error |

Each recording has 24 phases. The control runs first in a separate
process. DashDOM disables scripting. Lightpanda and Chromium parse the
same document bytes inertly. For the positive case, replay requires
the exact HTML and JavaScript hashes in order, and a control that reads
Loading. The loopback server records requests including denials. The
diagnostic checks include Lightpanda's error signal and Chromium's
exception event. The files omit raw logs and error messages.

For the scripted read, a new process starts with an 80-second deadline.
Cold wall time includes startup and the read. The sampler checks the
process tree every 5 ms and stops before shutdown. The harness records
startup time and handshake bytes separately, then counts only the
commands and reply bytes for the task. Chromium uses CDP and has no MCP
call count. The worker must exit cleanly. Successful reads need a 300 ms
quiet interval. These controls include deliberate failures and only one
positive case per browser, so the [history table](../../../history.html#evidence)
withholds speed comparisons.

Replay both runs on any development host with Python 3.11 or newer.

```sh
python -B benchmarks/compat/test_pilot_worker.py -v
python -B benchmarks/compat/pilot_worker.py --check docs/results/launch/pilot-control/workers.jsonl
python -B benchmarks/compat/pilot_worker.py --check docs/results/launch/pilot-control/workers-diagnostics.jsonl
```

For a fresh recording use the unprivileged Linux x64 guest with only
loopback, the three pinned executable paths and a new output path.

```sh
python3 -B benchmarks/compat/pilot_worker.py --host "$HOST_DESCRIPTION" --dashdom "$DASHDOM" --lightpanda "$LIGHTPANDA" --chromium "$CHROME" --out workers-new.jsonl
```

The [worker](../../../../benchmarks/compat/pilot_worker.py) checks the
same observation, input and metric fields as the public pilot. It
accepts no URLs, credentials, study tickets or external page sources.
A disconnected fixture cannot enforce public-site permissions, DNS,
robots rules, redirect handling or pacing for an authorized collector.

## Replaying request delays

On 2 January 2027 UTC the [recording](paced.jsonl) from the same
disconnected Debian guest captured 12 decisions. The three browsers
each completed one scripted read and correctly excluded three cases.
All 15 permitted resource reads waited at least 2.5 seconds. The three
attempts to load a disallowed path stopped before reading that resource.
Select **Paced offline checks** in [history](../../../history.html#evidence)
to inspect the waits for each case.

| Browser | Before document | Before external script | Quiet at answer | Decisions |
| --- | ---: | ---: | ---: | ---: |
| DashDOM v2.1.1 | 2.501 s | 2.561 s | 315 ms | 4/4 |
| Lightpanda 1.0.11 | 2.500 s | 2.572 s | 312 ms | 4/4 |
| Chromium 156.0.8078.79 | 2.500 s | 2.922 s | 316 ms | 4/4 |

The intervals above come from the single successful case per browser.
The first wait begins when the fixture supplies its robots rules. The
second begins when the document is ready and includes the separate
static control and scripted worker startup. Quiet time begins when the
loopback server finishes delivering the script. The numbers check the
request policy. They cannot support a browser speed comparison.

The [fixture](../../../../benchmarks/compat/pilot_paced.py) uses the
[reference collector's request policy](../../../../benchmarks/compat/roster_reference.py)
with a fixed in-memory loader. One document supplies both phases.
The rules require a 2.5-second delay and forbid `/denied`. The three
engines received matching body hashes, resource kinds and minimum waits.
Replay passes the evidence through the [same single-attempt checks](../../../../benchmarks/compat/launch_pilot.py)
as the public pilot. An initial match fails the control. A refused
request is denied, even when the page shows G24. A script error is
recorded as partial and the worker diagnostic is retained separately.

The VM had no external network adapter. The command accepts only pinned
workers and fixed local cases. It issues no tickets and cannot verify
live HTTPS interception, DNS, redirect handling or site permissions.
No public attempts were made.

Replay on any development machine with Python 3.11 or newer.

```sh
python -B benchmarks/compat/test_pilot_paced.py -v
python -B benchmarks/compat/pilot_paced.py --check docs/results/launch/pilot-control/paced.jsonl
```

To record a fresh run, use the [Linux x64 guest setup](../protocol-three/),
only loopback, an unprivileged account and a new output path.

```sh
python3 -B benchmarks/compat/pilot_paced.py --host "$HOST_DESCRIPTION" --dashdom "$DASHDOM" --lightpanda "$LIGHTPANDA" --chromium "$CHROME" --out paced-new.jsonl
```

## Replay offline

```sh
python3 -B benchmarks/compat/lightpanda_control.py --check docs/results/launch/pilot-control/controls.jsonl
python3 -B benchmarks/compat/test_lightpanda_control.py -v
python3 -B benchmarks/compat/pilot_lp_source.py --check docs/results/launch/pilot-control/selenium.jsonl
python3 -B benchmarks/compat/test_pilot_lp_source.py -v
```

For a fresh run use the [same Linux x64 guest and pinned executable](../protocol-three/).
Run as a non-root user with only loopback, Python 3.11+ and a new output path.
The harness accepts no page URL.

```sh
python3 -B benchmarks/compat/lightpanda_control.py --lightpanda /usr/bin/lightpanda --out controls.jsonl
python3 -B benchmarks/compat/lightpanda_control.py --check controls.jsonl
```

For the separate source control, use the unchanged bytes from an existing
checkout of the linked Selenium revision. The driver checks the digest
before starting the browser. Replay verifies that the recorded decision
matches the observations. A recorded miss retains its actual text and
reports `matched: false`.

```sh
python3 -B benchmarks/compat/pilot_lp_source.py --lightpanda /usr/bin/lightpanda --source "$SELENIUM/common/src/web/simpleTest.html" --out selenium-new.jsonl
python3 -B benchmarks/compat/pilot_lp_source.py --check selenium-new.jsonl
```
