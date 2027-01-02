# DashDOM progress

Updated 2027-01-02. DashDOM is distributed under the [MIT license](LICENSE).

## Launch verification merged into `main`

The launch evidence branch was merged into `main` at
[`331603e`](https://github.com/DattaDhebe/dashdom/commit/331603e6d688611acfcad2148c0529baf2ca978f).
This was a development merge, not a release. Review [the implementation,
evidence and remaining gates](docs/LAUNCH.md).
The starting revision [86a9d63](https://github.com/DattaDhebe/dashdom/commit/86a9d63afb7a7bdb8a311c83e1be743de7230d8d)
had [green main CI](https://github.com/DattaDhebe/dashdom/actions/runs/53165852886)
and in-progress open-root changes. Stable [v2.2.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.2.0)
is `f16a1f7`. The [public CI branch](https://github.com/DattaDhebe/dashdom/tree/codex/launch-native-check)
ran [five hosted install checks](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666) without tagging,
deploying or releasing. [Six platform jobs passed](https://github.com/DattaDhebe/dashdom/actions/runs/53205371477)
after the clipboard fixture fix.
Use the [tool inventory and build commands](docs/LAUNCH.md#build-and-replay)
and a fresh output directory. The following commands assume Windows x64,
a release build and the optional dependencies for the named tests.

| # | Checkpoint and evidence | Recheck or resume |
| --- | --- | --- |
| 1 | Verified [README first run](README.md#try-a-javascript-page) and release figures | `python -B scripts/compare_windows_releases.py --readme README.md` |
| 2 | Verified [both CLI and MCP modes](docs/results/launch/train/windows-x64.json), narrow screens, sharing and video | `python -B scripts/check_home.py --dashdom target/release/dashdom.exe` |
| 3 | [Five hosted installs](docs/results/launch/installs/#github-actions) passed on Windows x64 and both Linux and macOS architectures | `python -B scripts/check_install_reports.py` |
| 4 | [Read-only comparison](integrations/dashdom/) passed [16 development tests](docs/results/launch/background-reads/) including handled worker and EventSource failures | `python -B integrations/dashdom/test_needs_javascript.py --dashdom target/release/dashdom.exe --development` |
| 5 | [Ten sources reviewed](docs/results/launch/pilot/REVIEW.md), [request limits tested locally](benchmarks/compat/COLLECT_ROSTER.md#check-scripted-request-limits-offline), [6/6 offline examples](docs/results/launch/pilot-control/#two-candidate-documents) and [0/3 on the counter](docs/results/launch/pilot-control/#counter-source-separate-first-attempts). All 30 public attempts await a reviewer, approved isolated host and matched request controls | `python -B benchmarks/compat/launch_pilot.py --check docs/results/launch/pilot/v2` |
| 6 | [Issue form, guides](CONTRIBUTING.md) and [train preview](docs/TRAIN_RESULT.md) verified | `python -B scripts/check_contributing.py --form` |
| 7 | [24 npm archives reproduced](docs/results/launch/packages/#npm-archive-replay) and [fresh install, upgrade and uninstall verified on five targets](docs/results/launch/packages/#hosted-package-checks). No first publisher designated. Verify ownership and obtain approval before any upload | `python -B scripts/test_registry_consumer.py -v` |
| 8 | [Bridge ZIP](docs/results/launch/playwright/) passed 20/20 additional checks. `read.all` remains protected, 116/117 | `python -B integrations/cdp/test_shadow.py --replay` |
| 9 | [Hermes and LangChain](integrations/frameworks/SCRIPTED.md) reject failed background reads. [agent-browser](integrations/frameworks/AGENT_BROWSER.md) supports 7/10 tested operations | `python -B integrations/frameworks/test_scripted.py --dashdom target/release/dashdom.exe --hermes --langchain --development` |
| 10 | [Three evidence pages](docs/EVIDENCE.md), 68 validated rows with date sources and per-request waits | `python -B scripts/test_evidence_dashboard.py` |
| 11 | [Pinned consumer](examples/action-consumer/) and hosted Action passed. Four failure paths verified on all five targets | `python -B scripts/test_launch_install.py -v` |
| 12 | [Linux smoke](docs/results/launch/protocol-three/), [12 offline decisions with measured waits](docs/results/launch/pilot-control/#replaying-request-delays), [paired time](docs/results/launch/paired-linux/) and [both byte trials](docs/results/launch/background-reads/) passed. Public timings await #5 | `python -B benchmarks/compat/test_pilot_paced.py -v` |

## Development after v2.1.1

[Build 5240077](docs/results/mixed-tabs/) loads 21 API groups on demand.
The four basic and active trials finished with 500 tabs. The heavier
mixed test completed twice at 450 tabs and once at 500. The second
500-tab sample exceeded the 1,024 MiB limit by 14.06 MiB at revisit.
Median time for 20 tasks fell from 71.35 to 69.01 ms in this Windows
comparison. The highest private memory sample fell from 8.53 to 8.14 MiB.
Both measurements remain above the roadmap targets.

The build passed 692 Rust tests, 48 local browser checks, 987 URL cases
and the v1.0 client contract. Chrome and Edge disagreed on one component
fixture. Both Playwright clients passed 116/117. A Windows timeout at
IANA left the public-read schedule unscored.

[Build 6da3b85](docs/results/active-tabs/) completed both 500-tab trials
with IndexedDB, WebSocket cancellation and date formatting on every page.
Peak samples were 1,007.09 and 1,008.74 MiB. The previous build stopped
above 1,024 MiB in both launch orders. The new build passed 47 local
browser comparisons and 987 URL cases. Both Playwright clients passed
116/117 operations. A timeout interrupted the Windows public reads.
The runner now records the completed checks and the interruption without
assigning a score. The [Linux job](https://github.com/DattaDhebe/dashdom/actions/runs/53157491248/job/164615902261)
completed 64/64 reads on a separate network.

[Build ec47cb7](docs/results/on-demand-apis/) defers IndexedDB, WebSocket
and date formatting until first use. Peak working set samples in the
two 500-tab trials fell by 35.1 and 54.8 MiB. On standard and large
pages, median paired private memory savings at the tenth open ranged
from 0.66 to 1.36 MiB across four trials. Those pages skipped the new
modules. The earlier startup spike remains unexplained. Both builds
passed the database, socket and date checks. The newer build retained
64/64 public MCP reads, 987/987 URL cases and 116/117 Playwright operations.

[Build 3461e04](docs/results/slot-events/) passed 16/16 local slot
notification cases, up from 0/16. Chrome, Edge and Firefox passed all 16
in both runs. DashDOM retained all 12 declarative checks, the Lit click,
64/64 public MCP reads, 987/987 URL cases and 116/117 Playwright checks
in both clients. The 500-tab trial exceeded 1,024 MiB on the first run
and passed two repeats. One timing schedule showed a possible slowdown.
[All five memory runs and paired timings](docs/results/slot-events/#timing-and-memory)
remain available. No local case contributes to the public site score.

[Build c5110e6](docs/results/declarative-shadow/) passed 12/12 declarative
Shadow DOM checks, up from 2/12. Chrome, Edge and Firefox passed all 12
in both runs. A separate Lit 3.3.3 page updated a seat count through a
slotted button in DashDOM and Chrome. The build passed 64/64 public MCP
reads, 987/987 URL cases and 116/117 Playwright checks in both clients.
The 500-tab trial reached a combined working set sample of 1,001.0 MiB.
The [20-task comparison](docs/results/declarative-shadow/#timing-and-memory)
showed no clear speed change. These studies leave the public site score unchanged.

[Build 95a9638](docs/results/service-navigation/) read the desktop menu
with a single embedded rule and with the full GOV.UK Frontend 6.6.0
stylesheet embedded. DashDOM improved from 2/4 to 4/4 local checks.
Chrome, Edge, Firefox and WebKit passed all four in both runs. The
same build passed [64/64 public MCP reads](docs/results/service-navigation/mcp.json).
These results leave the separate 100-site score unchanged.

[Build 607fbc0](docs/results/runtime-pools/) passed 7,200 session checks
in four paired ten-tab trials. The new dense workload requires the page
script to count 1,000 div/span pairs before installing its click handler.
Median paired private memory savings at the tenth open ranged from
0.28 to 1.00 MiB per process. Each timing interval included zero.

[Build 0cdcfcc](docs/results/message-channels/) passed five message
channel cases, up from one. React scheduled tasks through a page-local
port during both mounting and hydration. The build also passed 64/64
public MCP reads, 987/987 URL constructor cases and 116/117 Playwright
operations in both clients. All 500 tabs completed the scripted trial
with a combined peak working set sample of 959.4 MiB. The
[paired measurements](docs/results/message-channels/#timing-and-private-memory)
showed higher private memory peaks on both attempts. Timing differences
were inconclusive.

The [tenth live study](docs/results/web-reads/#development-build-0cdcfcc)
recorded 17 clean reads, 48 partial reads and 35 other outcomes. Three
sites changed categories. None of the 65 matches required JavaScript
to reveal the answer. The [dashboard](docs/compatibility.html?run=0cdcfcc)
retains all 100 sites in the score when filtering.

[Build 745b171](docs/results/worker-blobs/) passed four local worker
cases, up from one. Chrome, Edge, Firefox and WebKit agreed on all
four outputs. The same build passed 64/64 public MCP reads on eight
URLs and a separate 500-tab run. The latter recorded a combined peak
working set sample of 952.1 MiB across 20 Windows processes.

[The first JavaScript rehearsal](docs/results/scripted-preflight/)
found a reference loader issue. After the fix, DashDOM, Chrome, Edge
and Firefox each found exactly one author on the scripted page and
none in the static control. The practice run earns zero study credit.
The [300-workflow plan](benchmarks/compat/ROSTER.md) still needs 200
reviewed task definitions and fresh first attempts.

The [interrupted v2.1.1 trial](docs/results/v2.1.1/week-interrupted.md)
recorded 389 rounds with no failed lifecycles before Windows restarted.
A fresh seven-day trial started on 1 January 2027 at 10:29 UTC. The
[driver check](benchmarks/compat/week_status.py) distinguishes an
active Windows process from an abandoned checkpoint. Completed rounds
from different runs never combine.

[Build 0a3d0ef](docs/results/selection-reads/on-demand/) loads the range
module on first use. A QuickJS test measured 38,759 heap bytes for
the module before it created any ranges. The new build used less memory
at initial open in both 500-tab comparisons. Peak samples rose in one
comparison and fell in the other. The build passed all four selection
workflows, all 560 range checks and [64/64 public reads](docs/results/selection-reads/on-demand/mcp.json).

[Build ac3d891](docs/results/selection-reads/) passed all four local
selection tasks, up from one on a43c3b1. Chrome, Edge, Firefox and
WebKit agreed with DashDOM on the position of 16 live ranges after
each of 35 edits. The build retained [64/64 public MCP reads](docs/results/selection-reads/mcp.json)
and [116/117 Playwright checks](docs/results/selection-reads/playwright.json)
in each client. At [500 scripted tabs](docs/results/selection-reads/script-500.json)
the highest combined working set sample was 1,002.7 MiB. The local
selection tests leave the 100-site study unchanged.

[Build a43c3b1](docs/results/media-fallback/) read all three local
announcements, up from one on 5a448ef. It exposes a page’s fallback
text when playback is denied. A separate click test confirmed the
page downloaded only its transcript. The build retained
[64/64 MCP reads](docs/results/media-fallback/mcp.json) and
[116/117 Playwright checks](docs/results/media-fallback/playwright.json)
in both clients. Its highest combined working set sample was 949.6 MiB
with [500 scripted tabs](docs/results/media-fallback/script-500.json).
These checks leave the 100-site results below unchanged.

[Build 5a448ef](docs/results/frame-reads/) passed all five local frame
checks, up from one on b46792e. Parent scripts can write a timetable in
pieces and copy content to the main page. Child scripts and network
navigation remain outside this API. The same build passed
[64/64 MCP reads](docs/results/frame-reads/mcp.json) and opened
[500 scripted tabs](docs/results/frame-reads/script-500.json) at once.
The highest combined working set sample was 941.7 MiB.

The [ninth Linux study](docs/results/web-reads/#development-build-5a448ef)
recorded 17 clean, 48 partial and 35 missed or unavailable reads.
All 65 matches were present in the original HTML. The
[dashboard](https://dattadhebe.github.io/dashdom/compatibility.html?run=5a448ef)
can now show only sites that changed outcome between comparable runs.

[Build b46792e](docs/results/date-reads/) passed five local date checks,
up from one on 2eb7660. It matched Node on 2,688 UTC formatting cases
across 28 locales and retained [64/64 public MCP reads](docs/results/date-reads/mcp.json).
The [500-tab run](docs/results/date-reads/script-500.json) reached
925.6 MiB at its highest combined working set sample. The local tests
leave the public website score unchanged. Crawlers now observe a failed
callback before they can act on a marker it set.

[Build 2eb7660](docs/results/blob-reads/#native-decoder-follow-up)
moves whole-body UTF-8 decoding into Rust and preserves the byte and
script limits. It retained all three binary comparison tasks and
[64/64 public reads](docs/results/blob-reads/decoder-mcp.json).
The [v2.1.1 Windows download](docs/results/mcp-reads/v2.1.1-2027-01-01.json)
also passed all 64 checks on 1 January 2027.

[Build 077ed44](docs/results/blob-reads/) passed all three local
timetable and ticket checks, up from one on a054d0f. Chrome, Edge,
Firefox and WebKit also passed all three. DashDOM now preserves binary
response bytes, supports document-local Blob URLs and can iterate
readable streams asynchronously. It retained **64/64 public MCP reads**,
987/987 URL cases and 116/117 operations in each Playwright client.
The [500-tab run](docs/results/blob-reads/script-500.json) passed with
910.3 MiB at the highest combined working set sample. The
[paired timings](docs/results/blob-reads/#timing-and-private-memory)
showed no clear speed change. The local checks add no public-site credit.

[Build a054d0f](docs/results/framework-clients/) passed all five local
Angular and Lit workflows, up from one on 6b82827. Chrome 159 passed
all five, as did [Edge, Firefox and WebKit](docs/results/framework-clients/#browser-comparison).
The new build also supports [modal dialogs](docs/SPEC.md#html-dialogs).
It retained 64/64 MCP reads, 987/987 URL cases, the v1.0.0 client
contract and 116/117 operations in both Playwright clients.
The [platform and packaging checks](https://github.com/DattaDhebe/dashdom/actions/runs/53097294018)
cover this source revision. The local workflows add no public-site credit.
The [500-tab check](docs/results/framework-clients/script-500.json)
passed with 905.2 MiB of combined working sets at the highest sample.
In the [timing comparison](docs/results/framework-clients/#timing-and-private-memory),
one schedule was slower and the other was inconclusive. Peak sampled
private memory rose from 9.36 to 9.72 MiB.

[Build 6b82827](docs/results/scheduled-callbacks/) supports intervals
and animation frame callbacks. Vue 3.5.13 now reaches the result
after a transition in both strict and recovery modes. The build passed
64/64 MCP reads, 987/987 URL cases and the v1.0.0 client replay.
Both Playwright clients passed 116/117 operations. All
[six platform jobs and packaging](https://github.com/DattaDhebe/dashdom/actions/runs/53091236524)
passed. The [paired comparison](docs/results/scheduled-callbacks/#timing-and-private-memory)
showed no clear speed change. Peak sampled private memory rose from
9.26 to 9.43 MiB.

The [eighth public run](docs/results/web-reads/#development-build-6b82827)
recorded 18 clean matches, 46 partial matches and 36 other outcomes.
All 64 matched phrases were in the original HTML. GNU returned a clean
match. Ubuntu and Hindi Wikipedia timed out after partial matches in
the previous run.

[Build 00e2b0d](docs/results/jquery/#independent-ready-handlers) recovered
the text from a second ready handler when the first threw an error.
Both jQuery versions produced one recorded exception. Strict mode
still stopped on the error. The build passed all 64 public MCP checks,
987 URL cases and the v1.0.0 client replay. Both Playwright clients
passed 116 of 117 operations. All [six platform jobs and packaging](https://github.com/DattaDhebe/dashdom/actions/runs/53086527965)
passed. [Timing and memory](docs/results/jquery/#callback-timing-and-memory)
were similar within a paired run on a busy Windows machine.

The [seventh public run](docs/results/web-reads/#development-build-00e2b0d)
recorded 17 clean matches, 48 partial matches and 35 other outcomes.
JavaScript failures after initialization fell from seven to two.
The five changed reads were partial. None required JavaScript to
produce the requested text.

[Build bbfa588](docs/results/jquery/) passed a scripted click with both
jQuery 3.7.1 and 4.0.0, matching Chrome. It retained 64/64 MCP reads,
987/987 URL cases and 116/117 Playwright operations in each client.
All [six platform jobs](https://github.com/DattaDhebe/dashdom/actions/runs/53027280263)
passed. The 500-tab scripted trial peaked at 842.9 MiB across 20 worker
working sets. On the separate 20-task workload, time was within the
measured variation and sampled private memory rose from 8.20 to 8.59 MiB.

The [sixth public run](docs/results/web-reads/#development-build-bbfa588)
recorded 16 clean matches, 43 partial matches and 41 other outcomes.
The two previously clean sites that dropped out were Arch Linux and
Hindi Wikipedia. All 59 matches were already in the HTML.

[Build 256471c](docs/results/document-256471c/) read the active chapter
and selected theme from a local Rust Book installation. It retained all
64 MCP checks. On [100 public sites](docs/results/web-reads/#development-build-256471c)
it returned 18 clean matches, 45 partial matches and 37 other outcomes.
In the local Windows comparison it took longer than the v2.1.1 source build.

After [reducing page setup work](docs/results/page-startup/), the new
build and v2.1.1 source both took a median 48.1 ms for 20 local tasks.
The new build passed all 64 public checks and the Rust Book replay.
Sampled private memory reached 7.66 MiB versus 7.54 MiB for v2.1.1.

The [500-tab trials](docs/results/page-startup/#500-simultaneous-tabs)
passed with scripts on and off. The scripted trial checked state by
clicking a button in every tab before the first revisit. The tests ran
on one Windows machine and do not establish sustained throughput.

## Version 2.1.1

The [v2.1.1 Windows ZIP](docs/results/v2.1.1/) passed all 32 Markdown and
32 CSS checks in [each of two runs](https://dattadhebe.github.io/dashdom/results/mcp-reads/).
Reading script-written authors recovered eight checks. Including train and
platform details in Markdown recovered four. These checks cover eight URLs.
The separate 100-site results remain unchanged.

All 30 release files passed verification. The Windows Python and Node
upgrades from v2.1.0 passed both MCP access modes.

## Version 2.1.0

[DashDOM v2.1.0](docs/results/v2.1.0/) lets scripted crawls choose
1–256 script slots per page and recover selected module exceptions.
The Windows ZIP read four of [five local fixtures](docs/results/v2.1.0/#script-limits-and-module-recovery)
with recovery and 96 slots. The default stayed at one. Expanding the
budget to 256 on [three public pages](docs/results/v2.1.0/#three-public-pages)
produced one partial match and no clean matches. The 100-site score
remains unchanged.

All six [candidate and release builds](docs/results/rebuilds/v2.1.0/)
matched byte for byte. Median launch time through MCP discovery ranged
from 2.57 to 13.49 ms on shared runners. The [paired Windows test](docs/results/v2.1.0/#ten-concurrent-javascript-opens)
found no clear difference in ten-session startup time. All 30 release
files passed verification. Windows Python and npm upgrades from v2.0.2
passed the SDK checks.

## Version 2.0.2

The [six tagged executables](docs/results/rebuilds/v2.0.2/) matched their
candidate builds byte for byte. Median launch time through MCP discovery
ranged from 3.47 to 11.90 ms across the [six hosted runners](docs/results/v2.0.2/).

For ten simultaneous JavaScript sessions on Windows, v2.0.2 completed
all opens sooner in [30 of 30 pairs](docs/results/v2.0.2/#ten-concurrent-javascript-opens)
against v2.0.1. The median time from releasing the pages to the final
verified reply fell from 108.3 to 51.7 ms. Median private memory sampled
after that reply fell from 18.71 to 15.27 MiB. These figures cover a
fresh worker on local pages. The public website study is still at v2.0.1.

## Version 2.0.1

All six [native builds](docs/results/v2.0.1/) passed. The startup medians
ranged from 2.90 to 14.64 ms. Five platforms have native packages.
The Windows ARM64 job tests the source build.

In the [fourth public study](docs/results/web-reads/#v201-recovery), 16
of 100 pages matched cleanly. Another 48 matched after a script issue.
The wider diagnostics recorded two blocked sources on previously clean
pages. All matched phrases were already in the HTML. The five local
[recovery cases](docs/results/recovery/) give no credit toward the
broader compatibility target.

## Version 2.0.0

The [tagged builds](docs/results/v2.0.0/) passed all six native checks.
Median startup through MCP discovery ranged from 2.81 to 13.18 ms.
All five packaged executables matched the runner hashes.

The [100-site preview](docs/results/web-reads/#v20-preview) kept all 100
original tasks. With recovery enabled, 18 matched cleanly, 33 matched
after a script issue and 49 missed or were unavailable. The initial HTML
contained every matched phrase.

The [custom element trial](docs/results/web-api/#definition-timing) improved
from one to four matches in four tests. The updated build also passed
all 74 earlier local API tests and replayed the v1.0.0 clients locally.

The [six-browser trial](docs/results/engine-4275478/) recorded 1,600
correct answers per browser. For 20 tasks the DashDOM median was
107.0 ms. The highest private memory sample in a separate run was
8.0 MiB. Both missed the 50 ms and 5 MiB targets. Ten 100-session
rounds passed. These measurements used one shared Windows machine.

The [native overlap trial](docs/results/static-sessions/) passed with
500 simultaneous tabs across 20 processes. It used JavaScript-off
loopback reads on a single Windows workstation. The [worker coordinator](integrations/cluster/)
and [human review helper](integrations/workflows/APPROVALS.md) have separate
checks. The coordinator completed two public project page reads and
skipped duplicate jobs. The [Linux Docker test](docs/results/worker-85e66ea/)
verified an unprivileged reader with networking disabled. Kubernetes
and live multi-host deployment remain unverified.

The [recovery tests](integrations/cluster/test_recovery.py) stopped a
child process just after a claim. A new coordinator marked that job lost
and dispatched only the pending read. A separate Windows run used
[`check_project.py --restart`](integrations/cluster/) with native readers.
The install guide returned HTTP 200 and 1,569 characters before restart.
The agents guide returned HTTP 200 and 987 characters after recovery.
Both reads reported limited output. The recovered queue kept the first
completion marker and discarded its page body. It finished with two jobs
done, one reply retained, no pending jobs and no repeated reads.

The [Rust reader](docs/RUST.md), [Go client](integrations/go/) and
[Java client](integrations/java/) each read the public install page.
All reported 1,569 body characters. Go and Java returned matching first
500 characters. These checks use the project's own page.

The [original v1.0.0 clients](docs/STABILITY.md#replay-the-v100-clients)
[passed locally](docs/results/engine-4275478/legacy-clients.json) on
the Windows development build. The CLI and 22 tool schemas passed the
original contract check. The Python and Node clients completed all 11
loopback requests, including the form action and profile restoration.
These tests exercise specific workflows across the version boundary.

## Version 1.9.0

The [tagged builds](docs/results/v1.9.0/) passed all six native checks.
Median startup through MCP discovery ranged from 3.84 to 14.71 ms.
All five packaged executables matched the runner hashes.

The [SDKs](integrations/clients/README.md#closing-a-worker) bound pending
requests and shutdown. Regression tests cover blocked writes, late
replies, process termination and cleanup failures. The read pool stops
intake when worker cleanup fails. See the [migration guide](docs/MIGRATION.md)
and the [source inventory](docs/DEVELOPMENT.md#source-inventory-and-signed-provenance).
Signing the primary bundle requires a tag. The seven-day stability test,
independent review and 1,000-workflow acceptance study remain open.

A [Next.js CI run](https://github.com/DattaDhebe/dashdom/actions/runs/52711869982/job/163135854180)
reported a stale revision on the timetable button. The regression test
forces an intervening DOM update without a timer. The patched worker passed
13 Next.js sessions and one Angular session locally. The original passed
seven local Next.js sessions, so the precise CI timing remains unknown.
The [week-long test](benchmarks/compat/SEVEN_DAY.md) has passed its
two-session smoke check only.

On the [patched Windows build](docs/results/engine-8fd8e8d/) all six
engines answered all 1,600 tasks each. DashDOM took 107.6 ms per 20
tasks at the median. Peak sampled private memory was 7.9 MiB. Both
missed the v1.9 goals of 55 ms and 6 MiB. Separately, 1,000 sessions
passed in ten rounds of 100 overlapping requests. The [earlier run](docs/results/engine-9f45728/)
predates the fix. Load on the shared machine varied between runs.

The [v1.5.0 rebuild comparison](docs/results/rebuilds/v1.5.0/) matched
four of six executables. Windows x64 and ARM64 differed. The Windows
jobs now request reproducible linking and compare a second link in the
same checkout. Cross-run equality still needs separate verification.

## Version 1.8.0

The [tagged builds](docs/results/v1.8.0/) passed all six native checks.
Median startup through MCP discovery ranged from 3.30 to 13.61 ms.
All five packaged executables matched the runner hashes.

The [Windows trial](docs/results/engine-113c270/) verified all 9,600
answers across six engines. DashDOM took 123.2 ms at the median for 20
tasks. Chrome took 9.7× as long, Edge 13.2× and Playwright Firefox 16.3×.
DashDOM reached 8.1 MiB of sampled private memory. All 1,000 sessions
passed in ten rounds of 100. Shared workstation load varied between studies.

The [inspector](integrations/devtools/) records requests, calls, console
metadata and sampled DOM changes. The local Windows checks covered
451 Rust tests, a documentation test, all 22 browser tools and 987 URL
cases. Chrome opened a trace from the current worker and Firefox exercised
the dashboard against an earlier worker. Both checks ran offline.
The dashboard shows completed requests at observation time. Process
sampling is limited to Linux and Windows. No collector received traces.

[Benchmark history](docs/history.html) replays measured values. The
[compatibility summary](docs/compat-summary.md) keeps public reads and
local test cases separate.

## Version 1.7.0

The [tagged builds](docs/results/v1.7.0/) passed all six native checks.
Median startup through MCP discovery ranged from 3.77 to 18.00 ms.
All five packaged executables matched the runner hashes.

The [Windows comparison](docs/results/engine-9831804/) checked 1,600
answers per engine. DashDOM took 172.0 ms per 20 tasks at the median.
Chrome took 10.1× as long, Edge 13.2× and Playwright Firefox 20.9×.
DashDOM reached 8.5 MiB of sampled private memory in a separate run.
All 1,000 sessions passed in ten rounds of 100. Shared workstation
load varied between studies.

The [setup command](docs/CLIENTS.md#project-setup) generated five
project configurations. The [local check](scripts/check_agent_setup.py)
parsed each one, started its command and discovered only
`dashdom_read`. Reapplying the same settings preserved the files.
The Windows test account could not create symbolic links. A separate
Windows junction check rejected a linked configuration directory
without creating a file in its target.

On Windows, [Codex CLI](scripts/check_codex.py) 0.180.0-alpha.5.1
loaded the generated TOML in an isolated home and discovered the reader.
In a second temporary configuration it discovered all 22 browser tools
and completed the local form check. Other client configurations still
need live host checks. No model call or user profile change was needed.

The [local package check](scripts/check_installed_sdk.py) installed a
temporary wheel and npm tarball offline. Both clients started a native
server, closed a session and used the native reader with DashDOM absent
from PATH. The [one-page helpers](integrations/clients/#one-page-reads)
check the reader's tool contract before sending a URL. The fixtures use the
v1.7 package layout. In a second Windows trial, temporary packages with the local
v1.6.0 and v1.7.0 executables upgraded in place. Both languages verified
the native digests and versions. A [separate workflow](.github/workflows/sdk-upgrades.yml)
checks published downloads after the package record is committed.

In two [paired trials](docs/results/agent-sdk/), the full browser showed
no conclusive timing change. The highest private memory sample increased
by 28 KiB and the optimized executable grew by 195.5 KiB.

The [framework checks](integrations/frameworks/#verification) used
installed Python and JavaScript LangChain tools, LlamaIndex, CrewAI and
AutoGen on Windows. Each read used the packaged engine. Separate tests
used a simulated Ollama endpoint and a simulated worker behind the real
HTTP bridge for n8n. No live model or n8n instance participated.

Both [installed clients](scripts/check_installed_sdk.py) read a short
window, clicked a counter once, rejected the same action ID and restarted
the stale read at the new revision. Click IDs last for one client.
The [workflow checks](integrations/workflows/) replay named static reads
with a configurable reply budget. Replaying a plan fetches fresh pages.

## Version 1.6.0

The [tagged builds](docs/results/v1.6.0/) passed all six native checks.
Median startup through MCP discovery ranged from 3.28 to 12.76 ms.
All five packaged executables matched the runner hashes.

The [shared Windows trial](docs/results/engine-679d0c7/) checked 9,600
answers across six browsers. DashDOM took 232.5 ms at the median for 20
tasks. Its highest sampled private memory was 8.3 MiB. On this workload
Chrome took 8.9× as long, Edge 10.2× and Playwright Firefox 27.4×.
The separate concurrency check passed all 1,000 sessions at up to 100
simultaneous opens. The workstation was also compiling code and running
two endurance trials. The results describe this run only.

Across successive builds, all four engines agreed on [73 of 74 local
API cases](docs/results/web-api/). The difference was the ordering of
custom element callbacks during HTML replacement. Storage, UTF-8 and
buffered response readers improved from 0/24 to 24/24. All four passed
eight SPA history cases, eight in-memory database cases, ten locale
cases and a separate 17-test Encoding sample. The separate
[event stream](docs/results/web-api/#server-sent-events),
[worker](docs/results/web-api/#dedicated-workers) and
[socket](docs/results/web-api/#websocket-text-messages) fixtures also
passed in all four engines. These results give no public website credit.

For the first set of API changes, [paired timing and memory trials](docs/results/web-api/cost/)
showed that the newer build took 4.7% to 7.6% longer per matched round
and used 124 KiB more sampled private memory. Loading IndexedDB on
demand did not consistently improve either measure. A later
[three-API comparison](docs/results/web-api/cost/#event-streams-workers-and-sockets)
measured 135.09 ms before and 138.00 ms after the changes. Both paired
intervals include zero change. The executable grew by 201.5 KiB and sampled private
memory peaked 168 KiB lower.

## Version 1.5.0

The [tagged builds](docs/results/v1.5.0/) passed all six native checks.
Median startup through MCP discovery ranged from 2.79 to 15.11 ms.
All five packaged executables matched the runner hashes.

The [shared Windows trial](docs/results/engine-991a76e/) verified 9,600
answers across six engines. DashDOM reached a median of 172.2 ms for
20 tasks and 7.1 MiB of sampled private memory. The Firefox ratio met
the target in this run. Time, memory, Chrome and Edge targets remain open. The [latest session checks](docs/results/engine-991a76e/)
passed ten rounds of 100 concurrent sessions after the button changes.
The [first endurance attempt](docs/results/engine-5c0e7ed/#endurance)
passed 412 rounds before two revisits failed in round 413. The
[24-hour test](benchmarks/compat/SOAK.md) now distinguishes tool errors
from protocol errors. The full day and [300-workflow study](benchmarks/compat/ROSTER.md)
remain open.

The [large static page](docs/results/cli-5c0e7ed/) used 18.6% less peak
working memory at the median. The smaller page used 0.5% more.
[Warm JavaScript initialization](docs/results/quickjs-installer/)
took about 24% less time in two paired series.

## Version 1.4.0

The [release checks](docs/results/v1.4.0/) cover 29 assets, all 22 MCP tools,
installation and upgrades from v1.3.0.

The [development checks](docs/results/engine-1638528/) cover discovery,
extraction and recovery. The [crawl guide](docs/CRAWLING.md) documents
single-origin discovery, optional structured fields and how to resume
with a verified output prefix. Both [Playwright clients](docs/results/playwright/)
passed 116 of 117 checks. The protected attribute remains restricted.

The [reference browsers](docs/results/engine-1638528/#matching-browser-observations)
agreed with DashDOM on the eight local pages. The [short concurrency run](docs/results/engine-1638528/#concurrent-sessions-and-connections)
verified 100 overlapping sessions in four processes. Long-term stability
and compatibility on a broader public website sample remain open.

## Version 1.3.0

The [release checks](docs/results/v1.3.0/) cover 29 assets, all 22 MCP tools,
installation and upgrades from v1.2.1.

The [worker checks](docs/results/engine-20b7a85/) cover Linux, macOS and
Windows on x64 and ARM64. Each host interrupted a local CPU-bound child,
kept two origins separate and discarded state after disposable calls.
The [operating system limits](docs/ARCHITECTURE.md#what-the-operating-system-enforces)
vary by mode. Independent review remains pending.

## Version 1.2.1

The [release checks](docs/results/v1.2.1/) cover 29 assets, all 22 MCP tools,
installation and upgrades from v1.1.0.

The [v1.2.0 workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52601347819)
stopped before publishing packages. The same-URL form regression read the
page title during navigation. The bridge now retires the old frames and
publishes the new execution contexts before waiting for worker cleanup.
The unchanged regression passed 24 consecutive runs on Windows. The
[frame checks](integrations/cdp/test_frames.py) also wait for the replacement
document and verify the number of POSTs.

The [Playwright matrix](docs/results/playwright/) covers 117 non-rendering
operations across 12 groups. The development worker and bridge passed
115 in both clients. Chrome for Testing passed all 117. A sensitive
attribute stays private and navigation can deliver the load event before
the client observes commit. This score covers the fixed local API checks.

## Version 1.1.0

The [release checks](docs/results/v1.1.0/) cover all 29 download files,
the MCP Registry entry, five packaged binaries, 30 startup measurements
and Windows npm and wheel upgrades.

The [implementation plan](docs/VERSIONS.md) covers v1.1.0 through v2.0.0.
The v1.1.0 work starts with [100 public page reads](docs/results/web-reads/)
and [local JavaScript actions](benchmarks/compat/INTERACTIONS.md). The
public test counts each site once and separates initial HTML, settled
reads and partial results. The [ten-session test](benchmarks/compat/SESSIONS.md)
checks overlap, state separation and reuse of session names.

On [5fd2016](docs/results/engine-5fd2016/), Linux x64 passed 57/57
local workflows, 60/60 checks on ten overlapping sessions and 987/987
pinned URL constructor cases. The [Windows comparison](docs/results/interactions/windows-57.json)
passed all 57 cases on each of four engines. The public recovery audit
found 16 clean and 32 partial matches. Neither result verifies the broader
website goal.

The [three local interactions](docs/results/interactions/) now pass in
DashDOM, Chrome, Edge and Firefox. DashDOM v1.0.0 missed the template
case. The source build supports cloning detached fragments and limits
document locators to inserted nodes in document order. The Playwright
bridge also supports [text and position selectors](integrations/cdp/SELECTORS.md).

The [stateless read launcher](integrations/isolation/#isolated-reads-on-linux)
starts a fresh Linux worker per tool call on x64 and ARM64. It restricts
reads to public HTTPS and disables page scripts. The standard CLI and MCP
server retain the host account's permissions. These changes leave the
[1.x interface commitment](docs/STABILITY.md) unchanged.

## Version 1.0.0

The [stable CLI and MCP interfaces](docs/STABILITY.md) have an executable
compatibility check against the 22 tools in v0.9.0. New locator tests
exercise controls beyond 1,000 elements. The optional broker verifies
Windows job limits and Docker settings before forwarding a request.
The project challenge page now renders its results with `replaceChildren()`.
Three local JavaScript pages pass with script-off controls. Broader
Playwright support, sandboxing and representative site testing remain
on the [roadmap](ROADMAP.md).

The [100-site v1.0.0 replay](docs/results/v1.0.0/#public-static-extraction)
recorded 63 original passes and 73 reviewed passes in each of four
browsers. Twenty-six sites were unavailable. The [visual comparison](assets/public-pages.svg)
keeps those sources in the total.

## Version 0.9.0

The [release](https://github.com/DattaDhebe/dashdom/releases/tag/v0.9.0)
added `dashdom_workflow`, `dashdom_network`, independent Playwright pages,
request cancellation and bounded crawl retries. The [verification report](docs/results/v0.9.0/)
records process measurements and a fresh static check of 100 sites.

## Version 0.8.0

The [v0.8.0 release](https://github.com/DattaDhebe/dashdom/releases/tag/v0.8.0)
adds `dashdom_history`, bringing the MCP server to 20 tools. Playwright
and MCP use the same journal for traversal and reload. The
[architecture guide](docs/ARCHITECTURE.md) shows per-page and per-session
worker modes, including the optional Windows Job Object.

| Check | Result |
| --- | --- |
| [Native release](https://github.com/DattaDhebe/dashdom/actions/runs/52438154646) | All six runners passed 20 tasks without retries. The five public executables match the hashes in the [hosted measurements](docs/results/v0.8.0/#hosted-process-measurements). |
| [Engine and Playwright](docs/results/v0.8.0/) | 203 Rust tests passed. The Windows release also passed 34 Playwright and CDP tests, including ARIA assertions and repeated-URL history, and four document policy checks. |
| [Worker isolation](integrations/isolation/) | Windows x64 and ARM64 checked the one-process quota and cleanup. Linux x64 exercised Landlock, seccomp and Docker. Windows job mode retains file and network access. Standard MCP sessions share a process. |
| [Browser comparisons](docs/results/v0.8.0/) | 987/987 pinned URL cases passed. DashDOM, Chrome, Edge and Firefox each passed 15 local tasks plus four setup-page tasks on identical inputs. DashDOM previously passed two of the four setup tasks. |
| [Public static replay](docs/results/site-audit/v070.md) | The v0.7.0 first attempt collected 32 of 100 documents. All four browsers passed 30 frozen checks. A separate follow-up collected 38 other pages. The 90% website goal remains open. |
| [Dedicated benchmark](docs/DEDICATED_LINUX.md) | 19 offline tests cover build provenance, launch and evidence checks. A physical reservation is still needed. |

The [installer](https://github.com/DattaDhebe/dashdom/actions/runs/52440140809),
[Docker](https://github.com/DattaDhebe/dashdom/actions/runs/52440140758)
and [public installation](https://github.com/DattaDhebe/dashdom/actions/runs/52440140795)
jobs passed. All 29 release files matched their GitHub digests. The
[MCP Registry entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/0.8.0)
matched the released manifest. On Windows, the npm archive and Python
wheel installed the same executable as the native ZIP.

## Version 0.7.0

The [developer preview](https://github.com/DattaDhebe/dashdom/releases/tag/v0.7.0)
ships 19 MCP tools including `dashdom_interact`. The [architecture diagram](docs/ARCHITECTURE.md)
shows how the CLI, native MCP server, isolated workers and Playwright bridge
use the same browser engine. The optional Python adapters are in the
[tagged source](https://github.com/DattaDhebe/dashdom/tree/v0.7.0/integrations).

| Release check | Result |
| --- | --- |
| [Release jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379) | Six runners passed all 20 automation tasks without retries. The five downloadable executables match the hashes in the [30 process samples](docs/results/v0.7.0/#hosted-process-measurements). Windows ARM64 was tested from source. |
| [Compatibility](docs/results/v0.7.0/) | All 198 Rust tests, 24 Playwright and CDP tests and 987 pinned URL cases passed. DashDOM, Chrome, Edge and Firefox each passed 15 local page tasks. The [earlier public site audit](docs/results/site-audit/) still leaves the 90% target open. |
| [Playwright](integrations/cdp/PLAYWRIGHT.md) | Focus, selection, typing, editing and a subset of XPath and regex locators are supported. Arbitrary client scripts, layout and hit testing remain unsupported. |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52379113379/job/162014744446) | The opt-in worker tests verified file access and process restrictions, resource limits and container cleanup. The default MCP server runs in one process without an OS sandbox. |
| [Dedicated Linux](docs/DEDICATED_LINUX.md) | All 14 offline launcher and evidence checks passed. No dedicated machine was available. The process samples above came from hosted runners. |

The [installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52381760446),
[image publication](https://github.com/DattaDhebe/dashdom/actions/runs/52381760454)
and [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52381760441)
passed. All 29 release files were verified against their published digests.
The [MCP Registry entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/0.7.0)
matched the released server manifest. On Windows, the npm archive and
Python wheel installed the same executable as the native ZIP.

## Pre-0.7.0 source checks

The December 29 Windows GNU source build passed 91 library tests, 4 CLI
tests, 100 MCP tests and one documentation test. The local checks covered
session isolation, document policy enforcement and Playwright 1.66.1.

| Check | Result |
| --- | --- |
| [JavaScript URL constructor](docs/results/compat-windows/urls-current.json) | 987/987, 54 fixed, zero skipped and zero regressions. |
| [Local compatibility suite](docs/results/site-audit/#local-javascript-regression) | 15/15 each for DashDOM, Chrome, Edge and Firefox. The earlier DashDOM build passed 14/15. |
| [Static site audit](docs/results/site-audit/) | The earlier optimized build and all three reference browsers passed 62 original and 72 revised checks among 73 available pages. Changes to the checks account for the difference. The 90% target remains open. |
| [Playwright](integrations/cdp/PLAYWRIGHT.md) | Native locator reads, form actions, filters, waits and selected assertions work through CDP. Layout-dependent actions remain outside the engine. |
| [Worker isolation](integrations/isolation/) | Nine native checks passed on Windows. [Linux x64 CI](https://github.com/DattaDhebe/dashdom/actions/runs/52368272745/job/161977491882#step:20:1) verified two restricted containers and cleanup. The official Node MCP client also completed a two-tab form check. |
| [Dedicated Linux](docs/DEDICATED_LINUX.md) | Eight offline launcher tests passed. The physical-host run is pending. |

## Earlier native measurements

The [native run for da7c7aa](https://github.com/DattaDhebe/dashdom/actions/runs/52357778217)
completed the same 20 local automation tasks on all six runners. Five
regular packaging targets also ran the Rust suite. Windows ARM64 checked
the executable architecture and ran the offline browser fixtures and
automation suite. These results predate the v0.7.0 release.

| Native runner | MCP startup | Idle memory | Executable | Tasks passed |
| --- | ---: | ---: | ---: | ---: |
| Linux x64 | 3.54 ms | 8.32 MB | 10.16 MB | 20/20 |
| Linux ARM64 | 3.33 ms | 6.96 MB | 9.25 MB | 20/20 |
| Windows x64 | 9.79 ms | 7.51 MB | 10.13 MB | 20/20 |
| Windows ARM64 | 12.04 ms | 8.80 MB | 9.11 MB | 20/20 |
| Apple silicon | 5.46 ms | 5.47 MB | 9.53 MB | 20/20 |
| Intel Mac | 11.91 ms | 3.68 MB | 9.68 MB | 20/20 |

Startup and idle use five fresh launches and the [engine measurement
procedure](docs/DEVELOPMENT.md#measure-the-engine). A separate child-process
measurement includes shutdown. On Apple silicon it recorded 4.78 ms CPU
and a 5.72 MB peak. The Intel Mac recorded 10.71 ms CPU and a 3.74 MB peak.
The [local Windows results](docs/results/compat-windows/) include slower
launches. These measurements do not establish dedicated hardware performance.

All 186 local Rust tests passed, including 48 multilingual workflows.
The Linux x64 job also exercised the [Playwright endpoint](integrations/cdp/PLAYWRIGHT.md),
[MCP Inspector](integrations/hosts/), [process limits](integrations/limits/),
the four [SPA exercises](tests/spa/) and the pinned URL cases. Next.js
traversed Back and Forward without a second document load.

That earlier build passed 933 of 987 URL constructor cases. Of 100 public site
candidates, 73 could be replayed as static documents. All four engines
matched 62 expectations and missed the same 11. These checks leave
general website and agent success rates open.

## Version 0.6.0

1. The [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52297949059)
   passed on Windows x64, Linux x64 and ARM64, Intel Mac and Apple silicon.
   The local suite passed 65 library, 3 CLI and 88 MCP tests plus the
   documentation test. Cases include concurrent imports, script limits,
   cancellation, scoped names, blocked mappings and CORS redirect checks.
2. The [Preact 10.26.4 exercise](docs/SPEC.md#single-page-application-checks)
   loaded the framework through an import map using both static and dynamic
   imports. Both modes rendered the six expected views across initial load,
   two clicks and three history traversals. A separate local two-origin run
   served the framework from a second port with an explicit CORS response.
   The module request sent the page origin and omitted cookies.
3. On Windows, [the route comparison](docs/CLIENTS.md#repeat-the-route-checks-locally)
   matched Chrome for Testing 159.0.8154.112, Edge 159.0.4402.78 and
   Playwright Firefox 162.0.1 on 31 checkpoints per language. The three
   page loads each fetched the timetable. Two requests for stops on one
   page fetched its module only once. These are checks of one workflow.
4. In an isolated profile Codex CLI 0.177.4 discovered 18 tools and
   completed the public [train exercise](https://dattadhebe.github.io/dashdom/routes.html)
   using the Windows release in English and Spanish. Both restored
   G24 after Back and Forward and found River Square on two clicks.
5. The [installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52299278598),
   [container build](https://github.com/DattaDhebe/dashdom/actions/runs/52299278486) and
   [installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52299278596) passed.
   The [official MCP Registry entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/0.6.0)
   matched the release metadata. Local Node and Python installations
   contained the same Windows executable as the native archive.
6. All 29 [release files](https://github.com/DattaDhebe/dashdom/releases/tag/v0.6.0)
   matched their SHA-256 digests. The local integrity check reused 24
   files from CI and downloaded five from GitHub. Installation tests
   also fetch public files. Download counts include automated requests.

## Version 0.5.0

1. The [release build](https://github.com/DattaDhebe/dashdom/actions/runs/52275410312)
   passed on Windows x64, Linux x64 and ARM64, Intel Mac and Apple silicon.
   The local suite passed 54 library tests, 2 CLI tests, 78 MCP tests and
   one documentation test. The [official SDK check](examples/mcp-client/check.mjs)
   loaded the timetable module once and verified repeated form values in
   document order, with no new requests on Back or Forward.
2. On Windows the [route comparison](docs/CLIENTS.md#repeat-the-route-checks-locally)
   matched Chrome for Testing 159.0.8154.112, Edge 159.0.4402.78 and
   Playwright Firefox 162.0.1 at 29 checkpoints in each of two languages.
   Each run included 13 history traversals and three explicit loads. Only
   those loads fetched the HTML and module. This result applies to the
   [train exercise](https://dattadhebe.github.io/dashdom/routes.html).
3. In a disposable profile, Codex CLI 0.177.4 discovered 18 tools and
   used the released Windows executable to complete the public exercise
   in English and Spanish. Both runs restored G24, platform 3 and the
   two selected filters after Back and Forward. The Claude plugin launch
   command also returned all 18 tools in a direct stdio check.
4. The [installer build](https://github.com/DattaDhebe/dashdom/actions/runs/52277320793),
   [container build](https://github.com/DattaDhebe/dashdom/actions/runs/52277320613) and
   [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52277320632) passed.
   Homebrew, Scoop and the two Linux images passed their install checks.
   Local Node and Python installs used the same Windows executable as
   the native ZIP. The [MCP Registry entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/0.5.0)
   matched the published bundle metadata and digest.
5. All 29 [release files](https://github.com/DattaDhebe/dashdom/releases/tag/v0.5.0)
   matched their SHA-256 digests. The local integrity check reused 24
   files built by Actions and downloaded 5 from the release. First-use
   Reader and automated installation tests also request public archives.
   Download totals include automation and do not count unique people.

## Version 0.4.0

1. The [release build](https://github.com/DattaDhebe/dashdom/actions/runs/52268166720)
   passed on Windows x64, Linux x64 and ARM64, Intel Mac and Apple silicon.
   Local checks passed 54 library tests, 2 CLI tests, 68 MCP tests and
   one documentation test. The [MCP client](examples/mcp-client/check.mjs)
   moved focus through a Japanese form, changed the radio selection
   and verified the exact body of a single POST.
2. Codex CLI 0.177.4 discovered 17 browser tools. In an isolated profile,
   a direct call sequence used Tab, ArrowRight and Enter on the English
   and Spanish [seat exercise](https://dattadhebe.github.io/dashdom/booking.html).
   Both receipts reported one submission. The exercise uses a local event
   handler and sends no booking request. Claude Code 2.1.351 installed
   the full plugin from GitHub and connected over stdio. Direct discovery
   using its installed launch command included `dashdom_press`.
3. The [installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52269936114)
   fetched five archives and the manifest once. Each platform verified
   the shared inputs before packaging. The [container build](https://github.com/DattaDhebe/dashdom/actions/runs/52269936092)
   and [installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52269936285)
   passed for the Linux images, Homebrew and Scoop.
4. All 29 [release files](https://github.com/DattaDhebe/dashdom/releases/tag/v0.4.0)
   matched GitHub's SHA-256 digests. The local integrity check reused 24
   files from Actions artifacts and downloaded 5 from the release. Separate
   installation tests also fetch public files. Download totals include
   automated requests and cannot establish a count of unique users.
   The [official MCP Registry record](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/0.4.0)
   matched the published bundle metadata.

## Version 0.3.0

1. The [release build](https://github.com/DattaDhebe/dashdom/actions/runs/52262129009)
   passed on Linux x64 and ARM64, Windows x64, Intel Mac and Apple silicon.
   The local Rust run passed 54 library, 2 CLI and 62 MCP tests. A live
   timetable change invalidated the previous revision. The official MCP
   client discovered 16 tools, including `dashdom_article` and `dashdom_table`.
2. All 29 [release files](https://github.com/DattaDhebe/dashdom/releases/tag/v0.3.0)
   matched their GitHub SHA-256 digests. The executables in the MCP bundle,
   Node package and Python wheels matched the five native builds. The
   [official registry entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/0.3.0)
   matched the published `server.json`.
3. The [installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52263923507)
   tested the wheels and published Debian, RPM and local WinGet packages.
   The [container workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52263923373)
   published both Linux images and offline downloads. Anonymous pulls
   resolve to the same image digests for `0.3.0`, `v0.3.0` and `latest`.
   [Public install checks](https://github.com/DattaDhebe/dashdom/actions/runs/52263923413)
   passed for Homebrew, Scoop and both Docker architectures.
4. Claude Code, GitHub Copilot CLI and Codex CLI installed Reader 0.3.0
   from GitHub into separate temporary profiles. Claude Code connected
   over stdio. Codex returned the transfer rule and train rows from the
   [public exercise](https://dattadhebe.github.io/dashdom/reading.html).
   The [Reader test](examples/mcp-client/check-reader.mjs) computes the
   cutoff from the article and selects G24 from the table. These checks
   used direct tool calls without asking a model to choose a tool.

## Version 0.2.0

1. [Source verification](https://github.com/DattaDhebe/dashdom/actions/runs/52253929613)
   covered the Rust API, CLI, MCP clients, packaged binaries and the 20-task
   smoke test on Linux x64 and ARM64, Windows x64 and both Mac architectures.
2. The [tag build](https://github.com/DattaDhebe/dashdom/actions/runs/52255167130)
   repeated the platform checks, published the [v0.2.0 release](https://github.com/DattaDhebe/dashdom/releases/tag/v0.2.0)
   and registered the [MCP bundle](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/0.2.0).
   Its registry entry matched the downloaded `server.json`.
3. The [native installer build](https://github.com/DattaDhebe/dashdom/actions/runs/52257017291)
   published five Python wheels, two Debian packages, two RPMs and
   local WinGet manifests. The [container build](https://github.com/DattaDhebe/dashdom/actions/runs/52257017237)
   published Linux x64 and ARM64 images and offline Docker archives.
   [Installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52257017221)
   passed for Homebrew, Scoop and both Docker architectures.
4. All 29 downloaded assets matched their GitHub SHA-256 digests. The MCP
   and npm bundles and Python wheels contained the same executable bytes
   and third-party notices as their native archives. On Windows, an empty
   reader cache populated on first use, then a second request returned
   the requested text range using the cached executable.

See the [changelog](CHANGELOG.md) for upgrade instructions. The v0.1.0
measurements and original release assets remain separate.

## Agent reading

The [automatic reader](https://dattadhebe.github.io/dashdom/agents.html?agent=reader)
installed from the public GitHub marketplace in isolated Claude Code,
Codex CLI and Copilot CLI profiles on Windows. Claude Code and Codex
connected to the local server. Copilot listed it as a plugin server.
The official MCP client discovered only `dashdom_read` before any browser
download, then read the public installation page and repeated the request
using the verified cache. [Five-platform CI](https://github.com/DattaDhebe/dashdom/actions/runs/52252388179)
passed, including the reader's network policy and isolation tests. Client
trust and tool selection still depend on the host. No model turn was used.

The full browser includes [long-page reading and search](docs/SPEC.md#read-and-search-long-pages)
as of v0.2.0. The published v0.1.0 binaries remain unchanged. On Windows,
the official SDK reconstructed a multilingual article in two sections
and found a phrase beyond character 4,000 without refetching the page.
The one-shot CLI located the same passage. Codex CLI 0.177.4 discovered
14 tools and verified the result of a form submission with `dashdom_text`.
Reproduce with `node examples/mcp-client/check.mjs target/release/dashdom.exe`
and `python -B scripts/check_codex.py target/release/dashdom.exe` after
[building and installing the test clients](docs/SPEC.md#developer-checks).

## Distribution

The [five-platform preflight](https://github.com/DattaDhebe/dashdom/actions/runs/52217160412)
passed on Linux x64 and ARM64, Windows x64, and Intel and Apple silicon
Macs. Each runner exercised 59 independent MCP tests on its extracted
archive. The official SDK and Codex both discovered all 13 tools. Each
runner also passed the 20-task correctness suite. The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52218067367)
published the [v0.1.0 release](https://github.com/DattaDhebe/dashdom/releases/tag/v0.1.0)
and its [official MCP Registry entry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/0.1.0).
The release includes the [registry metadata](server.json), a standalone MCP
bundle and an npm-compatible tarball. Use the checksums from that release
for downloads. Earlier development
archives below have their own digests, even when their filenames match.

After publication, all 14 original release assets matched GitHub's SHA-256
values. The executables and notices in both bundles matched their five
native archives byte for byte. The downloaded Windows executable passed
the SDK check, and npm installed the public tarball into an isolated prefix.
Its CLI returned the title of Example Domain over HTTPS.

The [container workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52245786460)
verified the release on native Linux x64 and ARM64 runners and published
both [GHCR images](https://github.com/DattaDhebe/dashdom/pkgs/container/dashdom)
and offline Docker downloads. Anonymous access to the multi-platform
`0.1.0` manifest returned both architectures.

The [installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52246195330)
installed all five wheels with pip and compared each executable to the
native release. Both Linux runners checked the extracted Debian and RPM
packages, dependencies, notices and executable bytes. WinGet validated
the local manifests on Windows. The 15 additional downloads bring the
release to 29 assets. Each file matched its public digest.

The [installation page](https://dattadhebe.github.io/dashdom/install.html)
and [developer challenges](https://dattadhebe.github.io/dashdom/challenges.html)
work in English and Spanish. Three local exercises test selectors, field
names and release selection using a sample and two variations each.

On Windows, `cargo publish --dry-run --locked --allow-dirty` built the packaged crate.
An isolated `uv tool install .` built the CLI via Maturin, and the installed
executable passed the [official SDK check](examples/mcp-client/check.mjs).
See the [installation options](docs/DISTRIBUTION.md) for how each package
is distributed.

## Agent interoperability

The [shared goal](GOAL.md) and [client guide](docs/CLIENTS.md) cover
local MCP, command-line JSON and embedded Rust. No particular host,
model provider or account is required to run the browser.

On 28 December 2026, the [Windows GNU package check](docs/results/agent-clients-windows-gnu/package.txt)
passed with all 59 independent Rust MCP tests. The official TypeScript MCP
SDK 2.6.0 on Node.js 24.22.3 negotiated MCP 2025-11-25 and discovered all
13 tools. It confirmed the default private-network restriction, then used a
dedicated fixture process to fill a Japanese field, submit once, wait for
the asynchronous result and close the session. A separate subprocess read
the title as JSON using the CLI. Codex CLI 0.177.4 also passed its isolated
host check. The [standalone example](examples/mcp-client/read-page.mjs)
returned the Example Domain title on a public HTTPS read.

The updated offline guide ships in `target/dist-agents`. The archive SHA-256
is `aa2836579b11ae4cfcc20737ea36229629819514eb9fa279622538984e863db6`.
It contains the unchanged executable measured below. The SDK is a
development dependency of the example only. The CI workflow includes
the same checks. [Hosted CI on `10a6da2`](https://github.com/DattaDhebe/dashdom/actions/runs/52216907982)
passed on Windows x64, Linux x64 and Apple silicon macOS. Other listed
host configurations were checked against their documentation only.

## Multilingual controls and compact replies

The [goal](GOAL.md) builds on `88cc799`. The browser implementation
is in `62dba71`. The
[research](docs/GOAL_RESEARCH.md) found that the original snapshot could
omit the label a person would use to identify a field. It also found that
forms and extraction accounted for 69.8% of MCP reply bytes.

The Rust API and `dashdom_controls` now expose paginated, named controls.
Callers can choose between a node reference and a live role/name target.
The browser checks the action against the current page and guards the
revision again before dispatch. Hidden or disabled controls cannot be
activated by reusing a snapshot reference within the supported DOM checks.
Full snapshots remain the default. See the
[tool contract](docs/SPEC.md#discover-and-act-by-name).

### Windows verification

| Check | Result |
| --- | --- |
| [Locked tests](docs/results/replies-windows-gnu/tests.txt) | 35 library, 1 CLI, 59 independent MCP and 1 documentation test passed |
| [Multilingual suite](tests/mcp_stdio/multilingual.rs) | 48 of the 59 MCP tests cover six locales, four workflows and two variants each. All passed in development and from the extracted archive |
| [Installed executable and Codex](docs/results/replies-windows-gnu/package.txt) | All 59 MCP tests passed after extraction. Codex CLI 0.177.4 discovered all 13 tools in a disposable profile and completed the form using compact results and a named button |
| Developer checks | Formatting, locked Clippy with warnings denied, both workflow syntax checks, 9 workload tests and 5 reply-accounting tests passed |
| [Compact replies](docs/BENCHMARKS.md#compact-mcp-replies-on-windows) | 53.80% and 53.83% fewer response bytes across the two trials. Both builds answered 1,600 of 1,600 correctly. Discovery overhead increased by 3,039 bytes per worker |
| v1 evidence | All eight saved runs and five archives verified against their own records |

The Windows GNU release under `target/dist-multilingual` is unpublished.
The archive SHA-256 is `13b227f279a5d7cb5808dc946005672546b8203cfcfb430d4ddce4b0eea82593`.
Its executable matches the measured candidate,
`724eda9126137de5c312e5ba7e6657f09e2892e1c9f09ab6e27b8b3e2592afb1`.
The original `target/dist` archives are unchanged. Test logs omit the
absolute checkout prefix.

To rerun in this working tree, first use the GNU environment setup below
under [Local build and verification](#local-build-and-verification).
Use a fresh directory for measurements.

```powershell
$env:Path = "$PWD\target\tooling\python;$env:Path"
cargo test --locked --all-targets
cargo test --locked --doc
cargo build --locked --release
.\scripts\package.ps1 -SkipBuild -DistDirectory target/dist-multilingual -CodexArchive target/tooling/codex-ci/codex.tgz
python -B scripts/measure_replies.py --baseline target/replies-baseline-88cc799/dashdom.exe --candidate target/release/dashdom.exe --out target/replies-next
python -B scripts/measure_replies.py --replay docs/results/replies-windows-gnu
```

The new results cover Windows x64 GNU and generated local pages. The
hosted Linux, macOS and MSVC results below belong to v1. The new build
has no fresh paired Lightpanda speed result. It cannot determine CSS
layout or provide a complete accessibility tree. Both browser builds
report 0.1.0, so use checksums to distinguish the packages.

## v1 baseline

The original browser implementation built on `0ed1efa`. The remainder
of this log records the scope and results of that milestone.

## Functionality

- The previous static prototype passed its 18 baseline tests on native Windows
  using the GNU toolchain and Rust LLD. The new Rust engine shares
  a live HTML tree, CSS queries, HTTP(S), cookies, history, per-origin storage,
  script workers and actions across the library, CLI and stdio MCP server.
- The independent [Rust client](tests/mcp_stdio.rs) starts the binary,
  negotiates MCP 2025-11-25, inspects tool schemas, calls tools and checks
  EOF shutdown. Three catalogs in Japanese and Marathi produce winners 10,
  33 and 8. The fixture varies response order, changes availability at the
  same seed, counts submissions, checks all candidates, follows the winning
  link and rejects the stale button.
- Tests also cover Arabic right-to-left content, international form values,
  encoding and media types, script deadlines, heap limits, credentials,
  cookies, storage, redirects, origin policy, cancellation and session closure.
  The workload runner negotiates MCP 2025-06-18.
- Form handling now supports common inline event attributes, string
  `FormData`, repeated fields and `URLSearchParams`. Script-free forms
  still work. An unsupported background navigation raises an explicit error.
  External scripts share a navigation deadline. New regression tests cover
  endless promise chains, storage replacement at the quota, and JavaScript
  prototype isolation.
- An additional concurrency test releases a pending fetch whose callback
  loops indefinitely. In another tab it requires an input event and its DOM
  update to complete before the busy tab returns the script timeout.
- Codex CLI 0.177.4 discovered all 12 tools on the extracted Windows and
  Linux releases and completed a local form workflow through its app server
  in temporary profiles. The user's regular Codex configuration is unchanged.
  No model turn was needed.
- Public HTTPS smoke checks initially exposed missing DOM APIs. After adding
  language preferences, adjacent HTML insertion, element reordering, class
  lists, cookies, data attributes, image elements and inline styles, the
  release extracted a French paragraph on Example Domain and the Wikipedia
  portal title with scripts enabled. These are limited checks on changing
  live pages. No claim is made about other interactions on those sites.
- See [the specification](docs/SPEC.md) for supported behavior, quotas and
  limitations. No full-browser or production security claim is made.

## Local build and verification

Native Windows 11 x86_64, Rust 1.101.0 GNU, Zig 0.14.1 as the C compiler,
Rust LLD linker. MSVC `link.exe` was absent. The initial GNU link using
the bundled GNU linker and LLVM import libraries failed at process startup.
Relinking with Rust LLD resolved that failure. No WSL was used. The default
Rust toolchain was left unchanged.

| Final local check | Outcome |
| --- | --- |
| Formatting and locked Clippy with warnings denied | Passed |
| Locked tests | 30 library, 1 CLI and 9 independent MCP tests passed |
| Rust documentation | 1 compile test passed |
| Release and installation | Built on Windows GNU. All [9 MCP tests](docs/results/windows-gnu-current/standalone.txt) passed again after extraction with the child search path removed |
| Codex app server | [Temporary registration, discovery, form, extraction, request log and cleanup](docs/results/windows-gnu-current/codex.txt) passed on the packaged binary |
| Harness | 9 tests and the release 20-task smoke passed |
| Workflow syntax | Both workflow files passed actionlint 1.7.12 |

Both locally built archives are unpublished. Each has a matching `.sha256` sidecar and
includes the executable, MIT license, third-party notices and an offline
[installation guide](docs/INSTALL.md).

| File under `target/dist` | Verified SHA-256 |
| --- | --- |
| `dashdom-0.1.0-x86_64-pc-windows-gnu.zip` | `077d3e955b75dc0bce0101de87c642916eb47a0e8f82e4f001dc1ecf2e52fe84` |
| `dashdom-0.1.0-x86_64-unknown-linux-musl.tar.gz` | `601340721327206cd00ba7cb873a89bb2f496d524505ec7c96885a386b30ed09` |

The Windows ZIP was repackaged to check the pinned Codex client during
packaging. Its executable matches the [Windows smoke](docs/results/windows-gnu-current/raw.jsonl)
byte for byte. Its PE imports showed system libraries only. The
[hosted Windows runner](#hosted-ci) separately tested the MSVC build.

A hardware-accelerated Debian Linux VM ran the cross-compiled static musl
release after checking the checksum and extracting the tarball. All
[30 library tests](docs/results/linux-whpx/testlib.txt), the
[CLI test](docs/results/linux-whpx/testbin.txt), the
[8 original MCP tests](docs/results/linux-whpx/proof.txt) and the
[9 harness tests](docs/results/linux-whpx/test.txt) passed as UID 1000.
The guest used loopback only. The Linux build ran without installed browser
or Rust dependencies. The VM had a Python interpreter for measurements.

A separate fresh VM checked the archive checksum, extracted the
[same executable](docs/results/linux-whpx/binary.txt) and passed all
[9 standalone MCP tests](docs/results/linux-whpx/standalone.txt) with
no Python, Lightpanda or glibc loader installed. The second stage loaded
Python for the [Codex probe](scripts/check_codex.py) and ran the Linux
Codex CLI against the same binary. The [client log](docs/results/linux-whpx/codex.txt)
refers to registration inside a disposable `CODEX_HOME`. No account,
model call or external network access was used in the guest.

The local build tools live under ignored `target/tooling`. In this working
tree, run the following in PowerShell to resume the native verification.
On a normal Windows MSVC installation with the SDK, omit the first five lines.

```powershell
. .\target\tooling\fallback\env.ps1
$env:Path = "$PWD\target\tooling;$env:Path"
$env:CC_x86_64_pc_windows_gnu = "$PWD\target\tooling\cc.exe"
$env:AR_x86_64_pc_windows_gnu = "$PWD\target\tooling\ar.exe"
$env:RUSTFLAGS = "-Clinker=rust-lld -Clinker-flavor=ld.lld -Clink-self-contained=yes"
cargo fmt --all -- --check
cargo clippy --locked --all-targets --all-features -- -D warnings
cargo test --locked --all-targets
cargo test --locked --doc
cargo build --locked --release
.\scripts\package.ps1 -SkipBuild
target\tooling\python\python.exe -B scripts/check_codex.py target/release/dashdom.exe
target\tooling\python\python.exe -B benchmarks/test_bench.py -v
target\tooling\python\python.exe -B benchmarks/run.py smoke --dashdom target/release/dashdom.exe --out target/next-smoke
```

Use a fresh smoke output directory. Python is for the developer probes only.
A normal development host can use `python` in place of the local interpreter.

## Performance

The packaged Windows executable completed the 20-task smoke with a
1.90 ms median, 7.62 ms p95, 323.37 tasks per timed second and 12,928 KiB
peak working set. All 20 answers and actions were correct.

A local Windows profile comparing two DashDOM builds led to caching the
built-in JavaScript installer bytecode and fixed CSS selectors. The profile
had 800 measured tasks per build. Dynamic task median fell from 3.64 ms
to 2.51 ms and form median from 6.81 ms to 6.02 ms. These exploratory
measurements are separate from the Linux comparison.

Both complete comparisons passed on Linux against Lightpanda 1.0.11. The
[earlier report](docs/results/linux-whpx/first/report.json) and the
[packaged build report](docs/results/linux-whpx/packaged/report.json)
each cover two trials of 40 balanced paired blocks. On the packaged build,
median block ratios were 0.3597 and 0.3965. The 95% upper bounds were
0.3897 and 0.4123. Every action, answer, warm-up, parallel check, shutdown
and group p95 check passed. The result applies to the frozen workload on
this Linux VM. See [the benchmark guide](docs/BENCHMARKS.md) for limitations,
commands and the original data. Recompute from this checkout with

```powershell
target\tooling\python\python.exe -B scripts/verify_results.py --dist target/dist
```

The following local commands repeat the packaged comparison using the
existing offline guest tools. Use a new output name for each run. For
another machine, follow the native Linux instructions in the guide.

```powershell
.\target\tooling\linuxbuild\build.ps1
.\target\tooling\linuxbuild\package.ps1
Push-Location target/tooling/linuxvm
..\python\python.exe make.py ../guestapps/guest.tgz ../../dist/dashdom-0.1.0-x86_64-unknown-linux-musl.tar.gz ../../dist/dashdom-0.1.0-x86_64-unknown-linux-musl.tar.gz.sha256 ../linuxbuild/mcp_stdio
..\python\python.exe boot.py paired03 compare
..\python\python.exe -B ../guestapps/audit.py paired03/results/paired-v1
Pop-Location
```

## Hosted CI

**All three native jobs passed on [`56380eb`](https://github.com/DattaDhebe/dashdom/actions/runs/52163718992).**
Each runner used Rust 1.101.0 and passed formatting, Clippy, 40 locked
tests, one documentation test and a release build. Each extracted package
passed the nine independent MCP tests again. Codex 0.177.4 discovered
all 12 tools and verified the form result and request log on every platform.
The Windows job also checked for dependencies on the Visual C++ redistributable.

| Native job | Correct | Timeouts / retries | Saved evidence |
| --- | ---: | ---: | --- |
| [Linux x64 GNU](https://github.com/DattaDhebe/dashdom/actions/runs/52163718992/job/161302367153) | 20/20 | 0 / 0 | [Raw log](docs/results/ci-56380eb/Linux-X64/raw.jsonl) · [Report](docs/results/ci-56380eb/Linux-X64/report.json) |
| [Windows x64 MSVC](https://github.com/DattaDhebe/dashdom/actions/runs/52163718992/job/161302367126) | 20/20 | 0 / 0 | [Raw log](docs/results/ci-56380eb/Windows-X64/raw.jsonl) · [Report](docs/results/ci-56380eb/Windows-X64/report.json) |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52163718992/job/161302366858) | 20/20 | 0 / 0 | [Raw log](docs/results/ci-56380eb/macOS-ARM64/raw.jsonl) · [Report](docs/results/ci-56380eb/macOS-ARM64/report.json) |

macOS skipped the Python resource accounting test because the harness
lacks a Darwin sampler. Its CPU and peak memory values are unavailable.
These DashDOM-only smoke runs check correctness. The paired measurements
are recorded under [Performance](#performance).

### Unpublished packages from `56380eb`

The six downloaded GitHub artifacts matched their SHA-256 digests. The
three archive checksums below matched the enclosed sidecars, and each
packaged executable matched its smoke log. GitHub retains the artifacts
for seven days. Later runs may produce different archives.

| Archive | SHA-256 |
| --- | --- |
| `dashdom-0.1.0-x86_64-unknown-linux-gnu.tar.gz` | `46ba5701d1214de60e2b47d27cfd44d8f3192b1e9b420c3d7f561c83b3b74f75` |
| `dashdom-0.1.0-x86_64-pc-windows-msvc.zip` | `e35ae886cfb1c7c381090352213c0aeb38a6bfa74ea9b89a0539ad7897367903` |
| `dashdom-0.1.0-aarch64-apple-darwin.tar.gz` | `ab96f63323e94eeba723189ed05546507041163bc4d97295f7eea066dd13bd9a` |

With those three archives and their checksum files under `target/dist`, run
`python -B scripts/verify_results.py --ci-dist target/dist`. Omit the option
to replay the saved logs without the binaries.

### CI cleanup issues

The [first run on `4dfc24f`](https://github.com/DattaDhebe/dashdom/actions/runs/52162239918)
passed on Windows MSVC x86_64 and macOS ARM64. Both completed the Rust
checks, independent tests on the extracted package, Codex registration,
form workflow and 20-task smoke.

Ubuntu passed its build, Rust checks, extracted MCP tests and Codex form.
Its temporary profile cleanup failed because a plugin marketplace clone
was still writing files. The probe now disables plugins only in its own
Codex processes. It still requires discovery of all 12 tools, the correct
answer, exact requests, session cleanup and a clean app server exit.

On [`8c7e432`](https://github.com/DattaDhebe/dashdom/actions/runs/52164663318/job/161305414254)
Windows passed the extracted MCP tests and Codex form, then reported
`WinError 32` while removing the temporary Codex executable. The probe
now retries only that file sharing error during cleanup for up to five
seconds. Local tests with a locked file confirmed that a brief hold clears,
a persistent hold fails, and unrelated errors propagate immediately.
Browser actions and Codex calls still run once.

The [manual benchmark workflow](.github/workflows/benchmarks.yml) can be
used for a separate hosted comparison after the workflow is available.

