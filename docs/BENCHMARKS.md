# DashDOM measurements

For v0.7.0, see the [startup and memory chart](results/v0.7.0/#hosted-process-measurements)
and [all 30 launch samples](results/v0.7.0/hosted.json) from the release jobs.
Those runs measure the DashDOM process alone. The browser comparisons below
use earlier builds and different workloads.

The [dedicated Linux runbook](DEDICATED_LINUX.md) covers machine checks,
binary hashes, the paired workload and the output files. Preview it with
`python3 -B scripts/dedicated_linux.py plan`. A reserved physical machine
was unavailable for this update. The Windows and hosted Linux figures
below remain specific to their recorded builds and environments.

## Browser comparison on Windows

[Explore the interactive chart](https://dattadhebe.github.io/dashdom/browsers.html) · [Raw timings](results/desktop-windows/raw.jsonl.gz) · [Report](results/desktop-windows/report.json)

**2026-12-28 · Windows 11 x64 · Playwright 1.66.1 · Python 3.13.11**

All six browsers returned the correct answers and request sequences for
all 1,600 measured tasks each. These are milliseconds per **20-task round**.
Each trial column gives the median of 40 rounds. Median and P95 pool all
80 rounds. The final column divides each browser’s unrounded median by
DashDOM’s unrounded median (102.46795 ms). A larger multiple means a
greater speedup for DashDOM.

| Browser | Version | Correct tasks | Trial 1 | Trial 2 | Median | P95 | DashDOM speedup |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DashDOM | 0.1.0 | 1,600 / 1,600 | 113.5 | 94.3 | 102.5 | 167.7 | **1.0×** |
| Chrome for Testing | 159.0.8154.112 | 1,600 / 1,600 | 1,554.8 | 1,347.7 | 1,407.8 | 2,255.7 | **13.7×** |
| Microsoft Edge | 159.0.4402.78 | 1,600 / 1,600 | 1,972.2 | 1,828.8 | 1,912.3 | 2,462.4 | **18.7×** |
| Brave | 159.1.101.68 | 1,600 / 1,600 | 2,007.2 | 1,689.3 | 1,837.0 | 2,710.5 | **17.9×** |
| Playwright Firefox | 162.0.1 | 1,600 / 1,600 | 2,563.1 | 2,373.4 | 2,505.8 | 4,586.4 | **24.5×** |
| Playwright WebKit | 27.2 | 1,600 / 1,600 | 1,237.9 | 1,145.4 | 1,202.7 | 1,882.4 | **11.7×** |

![DashDOM speedup for a 20-task Windows round using median times. 13.7× versus Chrome for Testing, 18.7× versus Edge, 17.9× versus Brave, 24.5× versus Playwright Firefox and 11.7× versus Playwright WebKit.](../assets/browser-times.svg)

### Individual task times

Each cell shows **median / p95** milliseconds per single task in that group.

| Browser | Documents | Extraction | Dynamic JS | Forms | Navigation |
| --- | ---: | ---: | ---: | ---: | ---: |
| DashDOM | 1.71 / 3.91 | 2.96 / 6.22 | 5.06 / 17.82 | 9.90 / 22.38 | 3.31 / 6.31 |
| Chrome for Testing | 48.31 / 80.39 | 48.00 / 80.57 | 47.21 / 75.26 | 102.45 / 180.73 | 104.68 / 198.08 |
| Microsoft Edge | 68.33 / 92.10 | 67.72 / 95.69 | 65.59 / 88.92 | 119.91 / 167.70 | 146.45 / 239.53 |
| Brave | 63.83 / 94.22 | 63.01 / 108.90 | 61.82 / 99.92 | 121.84 / 178.16 | 138.80 / 231.81 |
| Playwright Firefox | 85.81 / 205.49 | 84.03 / 168.88 | 79.58 / 173.70 | 173.81 / 340.05 | 182.74 / 502.47 |
| Playwright WebKit | 33.60 / 60.33 | 40.88 / 70.56 | 35.01 / 61.59 | 109.98 / 193.19 | 71.92 / 129.04 |

### What was measured

The [driver](../scripts/browser_bench.py) times one complete automation task
from navigation through the decoded answer. DashDOM uses the public
[v0.1.0 Windows x64 release](https://github.com/DattaDhebe/dashdom/releases/tag/v0.1.0)
with default MCP replies over stdio. The other five use the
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
The machine also ran other applications. The second trial was faster for
all six browsers. During teardown the fixture logged connection resets
while reading idle HTTP connections. All expected requests were accounted
for, and both trials passed the response and request checks.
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
Windows x64 build, Edge and Brave and extract the DashDOM release. Supply
their full executable paths. The [Firefox and WebKit builds](https://playwright.dev/python/docs/browsers)
come from Playwright. WebKit on Windows is distinct from Apple Safari.
The Firefox test build required Microsoft's `msvcp140_1.dll` on this host.
The benchmark used the installed Microsoft desktop runtime version
14.40.33728.0 alongside the temporary Firefox executable.

```powershell
python -m pip install playwright==1.66.1
python -m playwright install firefox webkit
python -B scripts/browser_bench.py --dashdom "$dashdom" --chrome "$chrome" --edge "$edge" --brave "$brave" --out target/browser-run
python -B scripts/browser_bench.py --replay target/browser-run
```

Only the private test process enables `--allow-private-network` to reach
the local fixture. Leave it out of normal agent configurations.

## Private memory on Windows

DashDOM’s largest observed private commit was **5.7 MiB**. Chrome for
Testing reached **631.6 MiB**, or **110.2×** as much. DashDOM’s figure was
**99.1% lower** using the unrounded byte counts. These are the largest
task-end samples across both trials. A higher value between samples could
go unobserved.

| Trial | DashDOM maximum | Chrome maximum | Chrome processes per sample |
| --- | ---: | ---: | ---: |
| 1 | 5.3 MiB | 595.1 MiB | 8–10 |
| 2 | 5.7 MiB | 631.6 MiB | 8–10 |

The [memory driver](../scripts/browser_memory.py) reran the same Windows
binaries and local task schedules separately from the timing study.
It used Python 3.13.11, Playwright 1.66.1 and psutil 7.2.2.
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
DashDOM ran as one process. No enumerated child exited during a scored sample.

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

### Linux measurements on 2026-12-27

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
