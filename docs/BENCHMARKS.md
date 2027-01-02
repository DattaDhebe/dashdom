# DashDOM measurements

[Explore benchmark history](https://dattadhebe.github.io/dashdom/history.html)
or [save a verified offline copy](../integrations/devtools/#compare-past-builds-and-releases).
The chart separates Windows development builds from hosted release jobs.
Run `python -B scripts/benchmark_history.py` to regenerate
[`results/history.json`](results/history.json) after adding a study.

## Public MCP reads

The v2.1.1 Windows ZIP passed [64 of 64 checks](results/mcp-reads/v2.1.1.json)
with the original answers and [64 of 64 after the desktop download changed](results/mcp-reads/v2.1.1-updated.json).
Each run covered eight URLs, two ways of reading each page and four rounds.
See the [results by page](https://dattadhebe.github.io/dashdom/results/mcp-reads/)
and [reproduction instructions](../benchmarks/compat/#public-mcp-read-checks).

## Published Windows downloads

The [seven Windows release comparisons](results/release-windows/) use
the executables from the x64 ZIPs. Each row includes a separate run of
all five reference browsers. [Replay v2.1.1](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.1)
or inspect the raw timings and memory samples in each release folder.

Check all seven reports and the main comparison with
`python -B scripts/compare_windows_releases.py --readme README.md`.
With Playwright 1.66.1 and Chromium available, run
`python -B scripts/test_browser_replay_ui.py`. Use `--executable PATH` to
select a local Chrome binary. The interface test serves only local files,
checks all 19 selections and verifies the error messages for mismatched
reports. No live website is required.

The [two 40-round schedules](results/v2.1.1/#variation-between-the-two-schedules)
cover all 80 rounds in the six-browser replay. The [matched warm runs](results/v2.1.0/#matched-warm-sessions)
and [ten-session comparison](results/v2.1.0/#ten-concurrent-javascript-opens) compare the
v2.0.2 and v2.1.0 ZIPs. The [previous study](results/v2.0.2/) remains available.
See the [protocol and replay instructions](../benchmarks/compat/STARTUP.md).

## Latest development measurements

The [callback comparison](results/jquery/#callback-timing-and-memory)
tested the same 20 tasks on a busy Windows host. The median changed from
101.70 to 101.12 ms and both builds reached 9.81 MiB in private-memory
samples. Only one of the two paired intervals excluded parity. Workload
on this machine varied between experiments.

The [HTML parser comparison](results/jquery/) checked jQuery 3.7.1 and
4.0.0 against Chrome. Both versions passed on bbfa588 and failed on
6a3a799. On the separate 20-task workload, median time changed from
48.38 to 48.86 ms. Both timing intervals included parity. Peak sampled
private memory grew from 8.20 to 8.59 MiB. The [500-tab trial](results/jquery/script-500.json)
measured combined working sets across 20 workers, a different measure.

The [desktop API comparison](results/document-256471c/) ran two optimized
Windows GNU builds in matched rounds. It records the cost of the new
APIs and checks the same local book pages in both builds. The six-browser
development studies below use separate timing runs.

Each study used the same 20-task workload on a shared Windows workstation.
Open a build to inspect both trials, the separate private-memory run and
the ten-session check. The Windows GNU executable has the same digest in
all three parts of each study. The downloadable Windows build uses MSVC.

| Development build | Median | Highest sampled private memory | All six browsers |
| --- | ---: | ---: | --- |
| [v2.0 · 4275478](results/engine-4275478/) | 107.0 ms | 8.0 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=4275478) |
| [v1.9 · 8fd8e8d](results/engine-8fd8e8d/) | 107.6 ms | 7.9 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=8fd8e8d) |
| [v1.8 · 113c270](results/engine-113c270/) | 123.2 ms | 8.1 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=113c270) |
| [v1.7 · 9831804](results/engine-9831804/) | 172.0 ms | 8.5 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=9831804) |
| [v1.6 · 679d0c7](results/engine-679d0c7/) | 232.5 ms | 8.3 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=679d0c7) |
| [v1.5 · 991a76e](results/engine-991a76e/) | 172.2 ms | 7.1 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=991a76e) |
| [v1.5 · 5c0e7ed](results/engine-5c0e7ed/) | 141.5 ms | 7.9 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=5c0e7ed) |
| [v1.4 · 1638528](results/engine-1638528/) | 190.5 ms | 7.7 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=1638528) |
| [v1.3 · 20b7a85](results/engine-20b7a85/) | 106.2 ms | 7.9 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=20b7a85) |
| [v1.2 · cf23c3d](results/engine-cf23c3d/) | 163.4 ms | 7.8 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=cf23c3d) |
| [v1.1 · 5fd2016](results/engine-5fd2016/) | 142.9 ms | 8.4 MiB | [Replay](https://dattadhebe.github.io/dashdom/browsers.html?build=5fd2016) |

Machine load varied. These cross-run differences cannot isolate an engine
change. Two endurance tests ran at one-minute intervals during
the latest study. The 95th percentile for DashDOM was 164.7 ms.
The [report](results/engine-4275478/timing/report.json) includes the
distribution for every browser. Speedups compare medians within one run.

[Short concurrency trials](results/engine-4275478/#concurrent-sessions-and-connections)
measure overlap and working sets across four processes. The
[static CLI study](results/cli-5c0e7ed/) compares fresh processes
on two page sizes. Each study uses a different memory measure.

## Release studies

The [v2.1.1 release measurements](results/v2.1.1/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v2.1.1/hosted.json).

The [v2.1.0 release measurements](results/v2.1.0/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v2.1.0/hosted.json).

The [v2.0.2 release measurements](results/v2.0.2/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v2.0.2/hosted.json).

The [v2.0.1 release measurements](results/v2.0.1/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v2.0.1/hosted.json).

The [v2.0.0 release measurements](results/v2.0.0/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v2.0.0/hosted.json).

The [v1.9.0 release measurements](results/v1.9.0/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v1.9.0/hosted.json).

The [v1.8.0 release measurements](results/v1.8.0/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v1.8.0/hosted.json).

The [v1.7.0 release measurements](results/v1.7.0/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v1.7.0/hosted.json).

The [v1.6.0 release measurements](results/v1.6.0/#hosted-process-measurements)
cover six runners and five packaged executables. [Download all 30 samples](results/v1.6.0/hosted.json).

The [v1.5.0 release measurements](results/v1.5.0/#hosted-process-measurements)
cover six runners and five packaged binaries. [Download all 30 samples](results/v1.5.0/hosted.json).

The [v1.4.0 release measurements](results/v1.4.0/#hosted-process-measurements)
cover six runners and five packaged binaries. [Download all 30 samples](results/v1.4.0/hosted.json).

The [v1.3.0 release measurements](results/v1.3.0/#hosted-process-measurements)
cover six runners and five packaged binaries. [Download all 30 samples](results/v1.3.0/hosted.json).

The [v1.2.1 release measurements](results/v1.2.1/#hosted-process-measurements)
cover six runners and five packaged binaries. [Download all 30 samples](results/v1.2.1/hosted.json).

For v1.0.0, see the [startup and memory chart](results/v1.0.0/#hosted-process-measurements)
and [all 30 launch samples](results/v1.0.0/hosted.json) from the release jobs.
Those runs measure the DashDOM process alone. The Windows studies below
measure complete automation tasks and browser process trees.

The archived v0.1.0 Windows runs include [timings](results/v0.1.0/desktop-windows/report.json),
[raw observations](results/v0.1.0/desktop-windows/raw.jsonl.gz),
[private memory](results/v0.1.0/memory-windows/report.json) and
[task-end samples](results/v0.1.0/memory-windows/samples.jsonl.gz).

The [dedicated Linux runbook](DEDICATED_LINUX.md) covers machine checks,
binary hashes, the paired workload and the output files. Preview it with
`python3 -B scripts/dedicated_linux.py plan`. A reserved physical machine
was unavailable for this update. The Windows and hosted Linux figures
below remain specific to their recorded builds and environments.

## Browser comparison on Windows

[Replay the benchmark](https://dattadhebe.github.io/dashdom/browsers.html?build=v1.0.0) · [Raw timings](results/desktop-windows/raw.jsonl.gz) · [Report](results/desktop-windows/report.json)

**2026-12-29 UTC · Windows 11 x64 · Playwright 1.66.1 · Python 3.13.11**

Both Windows studies used a locally compiled, optimized GNU build of
[DashDOM v1.0.0](https://github.com/DattaDhebe/dashdom/commit/a135112c697a57ea57decbb577737683bdc0d5ee).
The published Windows ZIP uses MSVC.
The executable’s SHA-256 was
`06af51ea1bb815cc83190f86c58c3ad22c231761ea8e0776c160b592f14c10ac`.

All six browsers returned the correct answers and request sequences for
all 1,600 measured tasks each. Times are milliseconds per **20-task round**.
Each trial column gives the median of 40 rounds. Median and P95 pool all
80 rounds. The final column divides each browser’s unrounded median by
DashDOM’s unrounded median (81.05005 ms). A larger multiple means a
greater speedup for DashDOM.

The [README replay](../README.md#benchmarks) starts the six browser
icons together and multiplies each median duration by five. The interactive
page scales the longest selected time to eight seconds. Each icon travels
at constant speed until its finish time. The motion illustrates the
reported statistics. We measured each browser separately. With reduced
motion enabled, use **Next** to inspect each finish or drag the clock.

| Browser | Version | Correct tasks | Trial 1 | Trial 2 | Median | P95 | DashDOM speedup |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DashDOM | 1.0.0 | 1,600 / 1,600 | 104.5 | 55.5 | 81.1 | 151.7 | **1.0×** |
| Chrome for Testing | 159.0.8154.112 | 1,600 / 1,600 | 1,188.3 | 626.1 | 903.6 | 1,469.5 | **11.1×** |
| Microsoft Edge | 159.0.4402.78 | 1,600 / 1,600 | 1,650.6 | 819.8 | 1,195.0 | 1,935.3 | **14.7×** |
| Brave | 159.1.101.68 | 1,600 / 1,600 | 1,571.9 | 773.2 | 1,210.9 | 1,938.8 | **14.9×** |
| Playwright Firefox | 162.0.1 | 1,600 / 1,600 | 1,927.1 | 829.4 | 1,395.8 | 2,679.2 | **17.2×** |
| Playwright WebKit | 27.2 | 1,600 / 1,600 | 1,012.1 | 543.6 | 837.1 | 1,203.1 | **10.3×** |

![DashDOM speedup for a 20-task Windows round using median times. 11.1× versus Chrome for Testing, 14.7× versus Microsoft Edge, 14.9× versus Brave, 17.2× versus Playwright Firefox and 10.3× versus Playwright WebKit.](../assets/browser-times.svg)

### Individual task times

Each cell shows **median / p95** milliseconds per single task in that group.

| Browser | Documents | Extraction | Dynamic JS | Forms | Navigation |
| --- | ---: | ---: | ---: | ---: | ---: |
| DashDOM | 1.15 / 2.70 | 2.08 / 4.07 | 4.05 / 15.62 | 8.74 / 16.86 | 2.13 / 5.05 |
| Chrome for Testing | 30.30 / 52.72 | 29.70 / 56.82 | 29.57 / 52.42 | 70.31 / 124.99 | 64.94 / 119.23 |
| Microsoft Edge | 41.28 / 69.55 | 41.47 / 70.31 | 39.54 / 68.17 | 79.53 / 131.42 | 95.39 / 180.87 |
| Brave | 39.53 / 73.45 | 38.51 / 70.61 | 39.64 / 71.35 | 80.86 / 159.17 | 89.40 / 175.56 |
| Playwright Firefox | 48.52 / 100.44 | 48.45 / 99.07 | 45.84 / 85.03 | 104.12 / 192.93 | 98.79 / 238.12 |
| Playwright WebKit | 23.36 / 38.51 | 26.95 / 42.14 | 25.44 / 36.88 | 77.59 / 126.44 | 49.64 / 91.26 |

### What was measured

The [driver](../scripts/browser_bench.py) times one complete automation task
from navigation through the decoded answer. DashDOM uses default MCP
replies over stdio. The other five use the
[Playwright adapter](../scripts/desktop_adapter.py) in headless mode. The
client calls, IPC, browser work, local HTTP requests and readiness waits
are all included. Process launch, tool discovery, fixture installation,
checking the answer and writing the log are outside the timer.

Each trial starts a fresh process per browser, keeps one page or session
warm and runs one unscored round per browser. A round contains four tasks
in each of five groups. The two trials use the original
[workload](../benchmarks/workload.py) and seeds 375923 and 887419.
All six browsers receive the same pages, values and task order for each
round. Only one browser runs tasks at a time. The driver shuffles browser
order every six rounds and rotates the starting browser within that set.
Each trial retains 40 scored rounds. The median and nearest-rank p95
summarize the 80 sums of task times per browser. The group rows summarize
320 individual task times per group per browser.

The fixture serves generated pages on loopback with caching disabled.
Each submission must reach the server once with the correct values.
Both form requests must arrive, in either order. The driver checks the
answer and the full task request sequence against the frozen workload.
It counts optional browser requests for `/favicon.ico` separately. An
incorrect answer, unexpected request, task over five seconds or launch
failure prevents a report. No task is retried.

Playwright waits for DOMContentLoaded, reads the live DOM, uses its field
and selection APIs, clicks via DOM events and observes the result marker.
DashDOM uses its default navigation, extraction, fill, click and wait tools.
The clients and browser capabilities differ. Desktop engines can also
perform layout and rendering work that DashDOM omits. The timings describe
these local workflows on one Windows machine. They cannot predict general
website speed, visual fidelity, memory use or page compatibility.
Every engine was faster in the second trial. DashDOM’s median shifted
from 104.5 to 55.5 ms and Chrome’s shifted from 1,188.3 to 626.1 ms.
The shared Windows machine also ran other applications. These timings
cannot predict performance on other machines or establish how much
the engine has changed since the earlier run.

An initial Chrome launch in a restricted environment closed before
the first task. The complete run used normal browser sandboxing and
fresh profiles. At trial shutdown, the local server logged connection
resets while waiting for requests. Each trial accounted for all 9,102
task requests plus four favicon requests. Replay validated the recorded
answers, requests, order, timings and digests for both trials.

The [Lightpanda study](#linux-measurements-on-2026-12-27) used an earlier
DashDOM build in a Linux VM and has its own baseline.

### Reproduce the browser chart

The [saved observations](results/desktop-windows/raw.jsonl.gz) include
warm-ups, timed answers, requests, elapsed nanoseconds and browser identities.
The [report](results/desktop-windows/report.json) includes versions, executable
hashes, per-trial summaries and the observation file's SHA-256. From the repo
root, use Python 3.11 or newer to replay the measurements without browsers
or third-party dependencies.

```sh
python -B scripts/browser_bench.py --replay docs/results/desktop-windows
python -B scripts/render_browsers.py --check
```

To collect a new run, use a fresh output directory on Windows with the
same versions. Install the [Chrome for Testing](https://googlechromelabs.github.io/chrome-for-testing/)
Windows x64 build, Edge and Brave and build DashDOM for `x86_64-pc-windows-gnu`.
Supply their full executable paths. The [Firefox and WebKit builds](https://playwright.dev/python/docs/browsers)
come from Playwright. WebKit on Windows is distinct from Apple Safari.
Firefox on Windows may also require Microsoft's `msvcp140_1.dll`.

```powershell
python -m pip install playwright==1.66.1
python -m playwright install firefox webkit
python -B scripts/browser_bench.py --dashdom "$dashdom" --chrome "$chrome" --edge "$edge" --brave "$brave" --out target/browser-run
python -B scripts/browser_bench.py --replay target/browser-run
```

Only the private test process enables `--allow-private-network` to reach
the local fixture. Leave it out of normal agent configurations.

## Private memory on Windows

On 2026-12-29 UTC the largest observed private commit for DashDOM v1.0.0
was **7.2 MiB**. Chrome for Testing reached **715.0 MiB**, or **99.4×** as much.
DashDOM’s figure was **99.0% lower** using the unrounded byte counts.
These are the largest task-end samples across both trials. A higher
value between samples could go unobserved.

| Trial | DashDOM maximum | Chrome maximum | Chrome processes per sample |
| --- | ---: | ---: | ---: |
| 1 | 7.2 MiB | 672.7 MiB | 8–10 |
| 2 | 7.1 MiB | 715.0 MiB | 8–10 |

The [memory driver](../scripts/browser_memory.py) reran the same Windows
binaries and local task schedules separately from the timing study.
It used psutil 7.2.2 to read the Windows process counters.

Each trial gave each browser a fresh profile or process, one 20-task
warm-up and 40 measured rounds of 20 tasks. Only one browser ran at a
time. DashDOM went first in trial 1 and Chrome went first in trial 2.
The driver verified the expected answers and HTTP requests for all
1,600 scored tasks per browser. Warm-up samples are excluded.

After each task, the driver summed Windows [private committed bytes](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters_ex)
for the browser process and its live descendants. This excludes the
Python fixture, Playwright driver and other applications. Private commit
can include memory outside physical RAM. It differs from the resident
memory measured in the Linux study. The process counters are read
sequentially, so short-lived child processes may be missed.
DashDOM ran as 1 process per sample. The driver counted 0 child process exits during scored samples.

[Raw measurements](results/memory-windows/samples.jsonl.gz) · [Memory report](results/memory-windows/report.json)

To collect a new run from the same executable versions, follow the
[Windows setup](#reproduce-the-browser-chart) above and install psutil.
The script checks both browser identities and executable hashes against
the timing report.

```powershell
python -m pip install psutil==7.2.2
python -B scripts/browser_memory.py --dashdom "$dashdom" --chrome "$chrome" --out target/memory-run
```

To verify the saved samples and regenerate the graphics offline, run
`python -B scripts/render_browsers.py`. Use `--check` to detect differences
without writing files.

## Compact MCP replies on Windows

On 28 December 2026 the Windows GNU release build completed all 1,600
measured tasks using **53.8% fewer reply bytes** than the v1 defaults.
Both builds made the same number of calls. This measures the amount of
data returned through stdio. Request size, model tokens, price and elapsed
time are outside this comparison. The [separate Linux study](#linux-measurements-on-2026-12-27)
used an earlier browser build and a different comparator.

| Trial | Correct per build | Calls per build | Default bytes | Compact bytes | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 800/800 | 1,800 | 1,899,178 | 877,420 | 53.80% |
| 2 | 800/800 | 1,800 | 1,900,468 | 877,484 | 53.83% |

Each worker's initialization and tool discovery replies grew from 5,440
to 8,479 bytes. A client doing only a short task may see an overall
increase. The [report](results/replies-windows-gnu/report.json) separates
startup and group totals. The largest absolute saving came from extraction.

### Reproduce the reply comparison

The [driver](../scripts/measure_replies.py) uses the original
[20 tasks and fixed seeds](../benchmarks/workload.py). It starts one
warm MCP worker per build for each trial, checks an unscored warmup
and alternates which build starts according to the balanced randomized
schedule. Each of 40 measured blocks contains all 20 tasks on both builds.
Both use the same local server, five-second task deadline and independent
answers and request oracle. There are no retries. Neither build receives
an expected answer.

The candidate asks for page text for documents, ordered strings for
extraction, compact references for navigation and forms, and receipts
for intermediate actions. It waits for ready content when needed. See
[the view definitions](SPEC.md#choose-how-much-to-return). Discovery by
translated name has its own [48-case functional suite](../tests/mcp_stdio/multilingual.rs).
The byte comparison uses the original form tasks with stable references.

The driver counts entire stdout lines including both result representations,
notifications and follow-up calls. Both trials must pass
`2 × compact bytes ≤ default bytes` independently with every warmup and
measured answer and action correct. A missing sample, extra fixture
request, deadline violation or unclean shutdown fails the comparison.

Replay the [saved MCP streams](results/replies-windows-gnu/) offline with
Python 3.11 or newer. The replay checks the [file hashes](results/replies-windows-gnu/manifest.json),
decodes the recorded replies again and compares calls, results and byte
counts with the [raw observations](results/replies-windows-gnu/raw.jsonl).

```sh
python -B scripts/test_measure_replies.py -v
python -B scripts/measure_replies.py --replay docs/results/replies-windows-gnu
```

For a new run, build the baseline at `88cc799` in a separate checkout
and the candidate here with `cargo build --locked --release`. Use the
same host, target and compiler settings. Supply the SHA-256 of your
baseline if it differs from the exact recorded Windows GNU executable.
Use a fresh output directory.

```sh
python -B scripts/measure_replies.py --baseline PATH_TO_V1 --baseline-sha256 SHA256_OF_V1 --candidate PATH_TO_CANDIDATE --out target/replies-new
```

The recorded run used Windows 11 x64, GNU Rust 1.101.0, Rust LLD, Zig
0.14.1 and CPython 3.13.11. Both binaries report version 0.1.0.
The first raw record contains the exact binary and source hashes. Its
`checkout_head` is the revision checked out during development. The
candidate source hashes in `candidate_sources` match the browser code
committed in `62dba71`.

## v1 verification status

The [20-task workload and independent driver](../benchmarks/) run over
native MCP stdio on loopback. Both browsers completed the smoke suite on
an x86_64 Debian Linux virtual machine. The harness tests passed on Linux
with CPython 3.13.5 and on Windows with CPython 3.13.11.

The [native CI runs](../PROGRESS.md#hosted-ci) checked all 20 tasks with
DashDOM alone on Linux x64, Windows x64 and macOS ARM64. The paired speed
results below come exclusively from the Debian VM.

The comparison uses the
[Lightpanda 1.0.11 release](https://github.com/lightpanda-io/browser/releases/tag/1.0.11)
and the SHA-256 digest of its x86_64 Linux asset from the
[release metadata](https://api.github.com/repos/lightpanda-io/browser/releases/tags/1.0.11).
The adapter follows the [native MCP interface](https://lightpanda.io/docs/reference/mcp-tools)
and [browser tools](https://lightpanda.io/docs/reference/browser-tools).
The exact binary reported version 1.0.11 and negotiated MCP 2025-06-18.

### Linux release comparison on 2027-01-01

In the [v2.1.1 comparison](results/launch/paired-linux/), both DashDOM
and Lightpanda 1.0.11 answered 1,600/1,600 timed tasks correctly. The
median paired block ratios were 0.4361 and 0.4318. Lightpanda used fewer
calls and returned fewer bytes. See [all five group p95 checks](results/launch/paired-linux/table.md)
and the [raw event stream](results/launch/paired-linux/paired/raw.jsonl).
These loopback measurements used a shared QEMU guest. They establish no
speed ratio on public websites.

## Linux measurements on 2026-12-27

**The packaged Linux build passed both trials.** On the frozen suite,
DashDOM took 64.0% and 60.3% less time by the median paired block ratio.
All 1,600 timed tasks per engine were correct. No warm-up, parallel task,
worker shutdown or resource measurement failed. No timeouts or retries
occurred. The largest group p95 ratio was 0.7031 for forms in trial 2.

| Trial | Paired blocks | Median time ratio | Paired 95% interval | Upper limit | p95 checks |
| --- | ---: | ---: | --- | ---: | --- |
| 1 | 40 | 0.3597 | 0.3462–0.3897 | 0.80 | 5/5 |
| 2 | 40 | 0.3965 | 0.3661–0.4123 | 0.80 | 5/5 |

| Trial | Engine | Correct | Median task ms | p95 ms | Tasks/s | Peak RSS KiB | Cold start ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | DashDOM | 800/800 | 2.55 | 7.84 | 297.80 | 9,580 | 2.94 |
| 1 | Lightpanda | 800/800 | 8.51 | 15.99 | 109.09 | 31,524 | 9.27 |
| 2 | DashDOM | 800/800 | 2.53 | 7.94 | 293.67 | 9,480 | 2.50 |
| 2 | Lightpanda | 800/800 | 8.26 | 14.94 | 115.89 | 31,244 | 6.44 |

| Group p95 in ms | DashDOM 1 | Lightpanda 1 | DashDOM 2 | Lightpanda 2 |
| --- | ---: | ---: | ---: | ---: |
| Documents | 2.03 | 8.16 | 2.32 | 7.75 |
| Extraction | 3.77 | 9.15 | 3.54 | 8.38 |
| Dynamic JS | 6.21 | 13.02 | 6.14 | 12.57 |
| Forms | 9.27 | 14.68 | 10.50 | 14.93 |
| Navigation | 3.65 | 21.23 | 3.97 | 19.02 |

The separate two-worker measurement gave 500.25 successful tasks/s for
DashDOM and 151.46 for Lightpanda. Each completed 40 measured tasks. The
single-worker rate uses summed task durations. The parallel rate uses wall
time. There is a tradeoff in response volume. Each trial required 1,800
DashDOM MCP calls and about 1.90 MB of replies because actions return page
snapshots. Lightpanda used 800 calls and about 0.237 MB of replies.

The [paired smoke](results/linux-whpx/smoke/report.json),
[raw comparison](results/linux-whpx/packaged/raw.jsonl) and
[full report](results/linux-whpx/packaged/report.json) include the exact
commands, answers, actions, timings, seeds and metrics. A separate local
check reconstructed the expected answers and actions and independently
recomputed the bootstrap and p95 comparisons across all 3,440 observations.
The raw JSONL SHA-256 is
`079b632c39def71de2e36f49a96a67342f69b7ad0891d211b5cce37a552fb547`.

### Verify retained evidence

Run `python3 -B scripts/verify_results.py` in the checkout. The
[verifier](../scripts/verify_results.py) replays all eight logs in memory,
checks their exact hashes and compares every report with the recomputed
statistics. It checks the measured browser and lockfile in Git revision
`88cc799` and the frozen harness in this checkout, allowing LF or CRLF.
In a shallow checkout, supply `--v1-source PATH` with a local export of
that revision. No branch switch or network access is required. The two
historical runs have different source hashes. The verifier accepts only
the recorded raw bytes and leaves the reports untouched.

With both measured archives and their checksum files available, run
`python3 -B scripts/verify_results.py --dist target/dist` to additionally
match both executables to the measured builds. A new compilation can
produce a different executable and should get its own measurements.

To check the three native packages from [run 52163718992](https://github.com/DattaDhebe/dashdom/actions/runs/52163718992),
unzip the three `dashdom-*` artifacts into one directory and pass that
directory to `--ci-dist`. The verifier compares each executable with the
hash in its [recorded smoke run](results/ci-56380eb/). The default replay
needs no downloads.

The measurements cover local generated sites and these specific workflows.
They do not predict latency on remote websites, rendering performance or
performance on other machines. The benchmark used an offline Linux guest
on a shared Windows 11 Intel Core i5-13450HX host. Scheduling and CPU
features exposed by the hypervisor can affect each engine differently.

| Environment | Value |
| --- | --- |
| VM | QEMU 11.2.0, Windows Hypervisor Platform hardware acceleration, pc machine, qemu64 CPU model, 2 virtual CPUs, 3 GiB RAM |
| Guest | Debian kernel 6.12.117+deb13-amd64, glibc 2.41, Hyper-V clock, loopback only |
| Resource controls | Unprivileged UID 1000, shared cgroup v2, memory.max 2147483648, cpu.max 200000 100000, affinity 0 and 1 |
| DashDOM | 0.1.0, locked release, static x86_64-unknown-linux-musl, Rust 1.101.0, rust-lld, Zig 0.14.1 as C compiler |
| Lightpanda | Official x86_64 Linux release 1.0.11, SHA-256 checked before invocation |

The Rust binaries were cross-compiled on Windows with
`cargo build --locked --release --target x86_64-unknown-linux-musl --bin dashdom`.
The guest ran both Linux executables directly. It had no compiler, Git or
CA bundle. The raw header's compiler and commit fields are null. The source
hashes identify the working tree based on `0ed1efa`. Lightpanda logged
“No certificates loaded” at startup. All fixture requests were HTTP.

### Earlier build

The first [paired run](results/linux-whpx/first/report.json) followed
Windows profiling and caching of the fixed selectors and built-in JavaScript
installer. Median block ratios were 0.3530 (95% interval 0.3360–0.3632)
and 0.3643 (0.3465–0.3809). All 3,440 observations including warm-ups
and parallel runs passed. Forms had the narrowest p95 margin. See the
[first raw log](results/linux-whpx/first/raw.jsonl). The packaged build above
includes subsequent changes to forms, storage and error reporting. The
variation in absolute latencies between runs warrants a dedicated-host
replication before extrapolating.

### Native Windows smoke run on 2026-12-27

This is a single correctness pass on loopback. The short timings include
client calls and readiness waits. Concurrent development work, OS scheduling
and the lack of a matched peer limit their use for performance inference.

| Observation | DashDOM 0.1.0 release |
| --- | ---: |
| Correct results | 20/20 (100%) |
| Timeouts and retries | 0 |
| Cold start through MCP discovery | 13.60 ms |
| Task median | 1.90 ms |
| Task p95 | 7.62 ms |
| Successful tasks per timed second | 323.37 |
| Process peak working set | 12,928 KiB |
| Sampled CPU time | 0.015625 s |
| MCP task reply volume | 47,293 bytes |

Windows 11 x86_64 build 26300, Intel Core i5-13450HX with 16 logical
processors, Rust 1.101.0 GNU, Zig 0.14.1 for C and CPython 3.13.11.
The [raw log](results/windows-gnu-current/raw.jsonl) includes all per-task calls,
requests, answers, timings, worker exit, and content hashes for the
uncommitted working tree based on `0ed1efa`. The
[report](results/windows-gnu-current/report.json) records `correct=true` and
`accepted=false`. Smoke mode has no comparison or bootstrap interval.
Replay it on Windows with `python -B scripts/verify_results.py`.
The [earlier Windows baseline](results/windows-gnu/report.json) is retained.

## Reproduction

Run from the repository root with stable Rust, Git and Python 3.11 or newer.
The benchmark uses only the Python standard library. DashDOM runs independently
of the driver. Use a fresh output directory for every attempt, including failures.
Keep the host idle. The runner uses loopback HTTP and explicitly enables
private networking for the local DashDOM fixture process.

```sh
cargo build --locked --release
python3 -B benchmarks/test_bench.py -v
python3 -B benchmarks/run.py smoke --dashdom target/release/dashdom --out target/bench-smoke
```

On native Windows use `python` and `target\release\dashdom.exe`. Smoke mode
runs one complete suite. Its report always has `accepted=false`.

On a dedicated **x86_64 Linux** host, use the official prebuilt Lightpanda
executable, check the digest before executing it, and run the paired smoke
test before measurement.

```sh
set -eu
curl -fL https://github.com/lightpanda-io/browser/releases/download/1.0.11/lightpanda-x86_64-linux -o target/lightpanda
echo '8734662871929c56651670a4ce382d5a08e8aa701db5cff333fff8296a1ec120  target/lightpanda' | sha256sum -c -
chmod +x target/lightpanda
python3 -B benchmarks/run.py smoke --dashdom target/release/dashdom --lightpanda target/lightpanda --out target/paired-smoke
systemd-run --user --scope -p MemoryMax=2G -p CPUQuota=200% \
  python3 -B benchmarks/run.py compare --dashdom target/release/dashdom --lightpanda target/lightpanda --out target/paired-v1
python3 -B benchmarks/report.py target/paired-v1
```

Comparison mode requires finite CPU and memory limits under cgroup v2. The
command places both browsers, the driver and the local server in one scope.
On a host already in a constrained cgroup, omit the `systemd-run` prefix.
Do not run other work in that scope. The runner checks the executable path,
the Lightpanda hash and the available limits. Keep the release build command
and compiler output with the run to establish build provenance.

The runner exits nonzero when correctness or comparison gates fail. The raw
file remains on disk. Rerun the final report command separately in that case.
Incomplete runs retain the observations collected before interruption and
cannot produce a passing report.

The manual [Paired Linux benchmarks workflow](../.github/workflows/benchmarks.yml)
builds the dispatched commit with Rust
1.101.0, verifies Lightpanda, then runs the paired smoke and comparison on
Ubuntu 24.04 using Python 3.13.11. Both phases run as the unprivileged runner
under the same 2 GiB and 200% CPU limits. The workflow retains available logs,
samples and reports for 14 days even on failure. Shared hosted hardware can
add timing noise. Confirm results on a dedicated host before making speed claims.

## Frozen workload

[workload.py](../benchmarks/workload.py) defines these task names, page
generators, inputs and expected results. The runner and report check the
SHA-256 digest of the generated schedules, inputs, fixture routes and
expected answers against a frozen value. Changing the cases, driver or
oracle invalidates earlier comparisons. Keep the harness hashes from the
run header with any result.

| Group | Four cases | Required result |
| --- | --- | --- |
| Documents | bulletin, japanese, long-article, redirect | Exact title and full body text, including a redirected page |
| Extraction | prices, stock, ratings, tags | Ordered values from 48 records using child, attribute, class and positional selectors |
| Dynamic JS | promise, timer, fetch, xhr | Value computed on the page after the specified event |
| Forms | platform, lookup, city, combined | Choose Linux, type an identifier, enter Japanese text, or combine two controls. Submit once and use both async responses |
| Navigation | link, chain, choice, via-redirect | Follow the requested link or chain, ignore a distractor and read the final heading |

Each case uses a fresh seeded path and the same generated content and URL
for each engine in the pair. The fixture sets `Cache-Control: no-store`.
The Python oracle checks returned values independently of browser output,
plus the exact HTTP request sequence, including submitted values. Only the
two form responses may arrive in either order. A duplicate, missing or
misdirected action fails the task. No tool receives the expected answer.

Both engines negotiate MCP 2025-06-18 and list tools over stdio. The
[client](../benchmarks/mcp_client.py) uses the first complete public result.
DashDOM returns snapshots on navigation and actions. The driver uses CSS
extraction for lists, fills controls by reference, clicks and waits for
`#ready` only when a complete output is absent. Lightpanda uses one native
`evaluate` call with a URL for documents and lists, or one `run` call with
page navigation, native actions, selector waits and extraction. The pages
open no popups, so the Lightpanda click option `waitForPopup` is false.
Both workflows require the complete delimited output on asynchronous pages.
Neither uses a fixed client sleep or an answer-specific wait.

## Measurements and gates

Two fresh pairs of processes use seeds 375923 and 887419. Each trial starts
with one unscored full warm-up per browser. In each of the next 40 blocks
one warm worker runs the full shuffled task order, then its peer runs the
same order. Each browser starts 20 blocks. The driver times each task with
`perf_counter_ns` from initiating the first call until the complete usable
answer is decoded. All intermediate calls and waits count. Oracle checks,
fixture installation and logging are outside this interval. A five-second
task deadline applies to each browser. No retry is allowed.

For each block sum the 20 elapsed times per browser and divide DashDOM by
Lightpanda. Bootstrap the median over 10,000 resamples of 40 whole block
ratios with replacement, using each trial seed plus one. The percentile
interval uses nearest ranks 2.5% and 97.5%. Each trial must have an upper
bound of **0.80 or less**. For every group compare the nearest-rank p95 of
160 individual task times per engine per trial. Each DashDOM p95 must be at
most 1.05 times its peer. Both trials must pass. A failed answer or action,
timeout, missing observation, worker cleanup error or failed warm-up prevents
acceptance. The report also checks the independent parallel run.

Keep `raw.jsonl`, `report.json` and all worker stderr files. The raw header
records versions, source and executable hashes, platform, CPU, cgroup limits,
seeds and command arguments. Individual records include task, result, observed
routes, errors, elapsed time, calls and response bytes. The report recomputes
answers and action checks from the seeds and checks sample ordering.

Group and trial metrics include median, p95, correctness, timeouts, successful
tasks per timed second, and response bytes. The token estimate is a coarse
four-bytes-per-token heuristic over all MCP reply bytes.

The driver samples the browser process outside each timed interval.
`cpu_s` sums task deltas in user and kernel CPU seconds. Linux uses
`/proc` ticks. Windows uses
[GetProcessTimes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes).
Short tasks can show zero CPU due to OS accounting granularity.
`peak_kib` is the highest sampled process lifetime peak, including startup.
Linux uses high-water RSS and Windows uses the
[peak working set](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters).
A group can inherit an earlier peak. Unsupported or unavailable metrics are
null. The first Windows debug smoke predates resource sampling.

Cold start spans process launch through discovery. Parallel throughput is
measured separately with two new warmed workers per engine and two full
concurrent suites. Neither contributes to the paired latency ratios.

## Browser logos

The charts use the DashDOM swift and local copies of the
[Chrome for Testing](https://github.com/alrra/browser-logos/tree/main/src/chrome-test),
[Microsoft Edge](https://github.com/alrra/browser-logos/tree/main/src/edge),
[Firefox](https://github.com/alrra/browser-logos/tree/main/src/firefox),
[Brave](https://github.com/alrra/browser-logos/tree/main/src/brave) and
[WebKit](https://github.com/alrra/browser-logos/tree/main/src/webkit)
icons from Browser Logos, plus [Lightpanda’s site icon](https://cdn.lightpanda.io/website/assets/images/favicon/favicon-96x96.png).
The marks belong to their respective owners and identify the software in
the comparison. The Firefox and WebKit rows use Playwright builds.
