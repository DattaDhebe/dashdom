# DashDOM v2.0.2 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300) built
[v2.0.2](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.2) from
[c1888f0](https://github.com/DattaDhebe/dashdom/commit/c1888f019306652cf2ff5dafb8ff395bb2323bb0).
The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52776984993) and tagged builds produced
matching executable hashes on [**6 of 6 platforms**](../rebuilds/v2.0.2/comparison.json).
The [stability commitment](../../STABILITY.md) covers the core CLI and MCP interfaces.

The [concurrent opening comparison](#ten-concurrent-javascript-opens) measures
local JavaScript sessions on Windows. No new public website study was run
for v2.0.2. The [v2.0.1 study](../web-reads/#v201-recovery) remains separate.
The 90% website compatibility target remains unverified.

The [worker controls](../../../integrations/isolation/) vary by operating system.
Comprehensive sandboxing and independent review remain open. These studies
measure neither dedicated hardware nor public network performance. Seven-day
stability and 95% success across 2,000 website workflows remain unverified.

## Packages and upgrades

The [package record](packages.json) lists 30 GitHub release files.
Its five executable hashes match the hosted measurements. See the
[upgrade guide](../../MIGRATION.md#upgrade-to-202) for the CLI and MCP contract.

The archive checks matched all 30 downloads against their published
digests and the five native executables against the npm archive, MCP bundle
and Python wheels. The MCP Registry bundle digest matched. The Windows ZIP
passed the [1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

On Windows x64 the offline npm and Python wheel upgrades from v2.0.1
installed the v2.0.2 ZIP executable byte for byte. The installed Python and
Node.js clients passed their local SDK checks.

- The [installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52783135393) covers Python wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52783135175) covers Linux x64 and ARM64 images and a shared tag.
- The [public installation workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52783135182) covers Homebrew, Scoop and both Linux image architectures.

### Verify a local copy

Use Python 3.11 or later with a checkout containing the v2.0.2 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v2.0.2)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/2.0.2) as
`registry.json`. Place every release asset in `downloads`. Run the
[offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v2.0.2/hosted.json registry.json --check docs/results/v2.0.2/packages.json
```

The checker compares the local tag with the measured commit, verifies
download hashes and reads packaged executables without running them.
Check the signing workflows and source revisions separately.

### Build provenance

The [source record](provenance.json) identifies the tag commit for 15
primary files, including the CycloneDX inventory. The installer and image
workflows use [main at c752466](https://github.com/DattaDhebe/dashdom/commit/c7524667bd315b406a71415f5627a37dd88f96ec) for 11 installer
files and four image files. The image attestations cover the downloadable
archives and checksums. Separate OCI registry references are outside their scope.
Follow the [attestation checks](../../DEVELOPMENT.md#check-the-published-downloads)
to verify each file against its workflow.

## Hosted process measurements

![Launch times, idle memory and executable sizes for all six runners](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364226056) | 3.47 | 9.79 | 11.88 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364225964) | 3.62 | 8.13 | 10.82 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364226054) | 10.60 | 4.28 | 11.52 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364226132) | 11.76 | 6.36 | 11.32 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364225889) | 11.73 | 8.03 | 12.11 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364225563) | 11.90 | 9.47 | 10.91 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) measure launch through MCP initialization
and tool discovery. Each row gives the median startup time and idle memory
over five launches. Idle memory was sampled after 200 ms with no open
page. Linux and macOS report RSS. Windows reports working set. MB is decimal.
The targets require startup below 20 ms, idle memory below 20 MB and
an executable smaller than 15 MB. All six runners met all three targets.
Shared runner load varies.

Run `python -B scripts/render_hosted.py docs/results/v2.0.2 --check`
to compare the chart and table with the samples.

## Script recovery checks

The [Windows ZIP and five reference browsers](recovery.json) passed all
60 checks on the [five local pages](../recovery/). DashDOM ran with and
without script recovery. Chrome for Testing, Edge, Brave, Playwright Firefox
and Playwright WebKit each ran with scripts disabled and enabled. The
strict DashDOM controls require three reads to stop on a script error.
These local cases contribute no public website successes.

Run `python -B scripts/check_crawl_recovery.py --verify-release 2.0.2`
to check the executable digest, fixtures and outcomes.

## Windows ZIP comparison

The [Windows replay](../release-windows/#v202) compares this x64 ZIP
with five reference browsers. DashDOM took **128.2 ms**
at the median and **331.5 ms** at P95 for 20 local tasks
per warm round. The [timing records](../release-windows/v2.0.2/timing/report.json)
replayed with 1,600 correct answers per browser over 80 rounds.

The separate [memory run](../release-windows/v2.0.2/memory/report.json)
sampled a high of 9.1 MiB of private
memory for DashDOM. Short peaks may be missed. The [session check](../release-windows/v2.0.2/sessions-windows.json)
verified 30 requests across 10 overlapping sessions in one process.
See the [previous ZIP](../release-windows/#v201) for the earlier warm-session study.

The [Playwright matrix](../release-windows/v2.0.2/playwright.json) passed
116 of 117 predefined non-rendering operations in both
Python and Node.js. The `read.all` case requests a protected attribute. The fixed [operation set](../playwright/)
cannot establish full Playwright compatibility.

### Variation between the two schedules

All six browsers had a higher median in the first 40 rounds than in the
second 40. The two schedules use different seeds and ran at different
times. All measured rounds are included. The study cannot isolate the
effect of the schedule from other changes in system load. The loopback
server logged two connection resets after the last round of each schedule.
All six browsers still returned every expected answer.

| Browser | Seed 375923 median (ms) | Seed 887419 median (ms) | Combined median (ms) | Combined P95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| DashDOM | 230.0 | 101.2 | 128.2 | 331.5 |
| Chrome for Testing | 1,764.9 | 904.7 | 1,175.4 | 2,347.8 |
| Microsoft Edge | 2,053.7 | 1,228.1 | 1,603.2 | 2,380.3 |
| Brave | 2,084.9 | 1,128.6 | 1,485.8 | 2,812.8 |
| Playwright Firefox | 4,736.2 | 1,464.3 | 1,883.0 | 9,934.9 |
| Playwright WebKit | 1,689.0 | 786.6 | 964.8 | 3,052.4 |

The speedups in the [browser replay](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.0.2)
divide the combined medians before rounding. The separate v2.0.1 warm
trial used the same workload at another time. In that trial, DashDOM
recorded a lower P95 of 189.7 ms and lower sampled private memory of
7.8 MiB. The two warm trials cannot establish how much the patch changed
steady-state performance.

### Matched warm sessions

To check whether the startup improvement persisted in warm sessions,
we ran both Windows ZIPs together in a separate experiment. **The warm
timing difference was inconclusive.** Both 95% intervals include 1.

Each schedule kept two workers open. After one warm-up, both workers
ran the same 20 local tasks in each of 40 rounds. Each version ran
first in 20 rounds. The memory pass ran separately, one worker at a time,
and reversed the order of versions for the second schedule.

| Windows x64 ZIP | Median per round | P95 per round | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| v2.0.1 | 119.2 ms | 175.4 ms | 8.36 MiB |
| v2.0.2 | 117.4 ms | 142.6 ms | 8.83 MiB |

Each version completed 1,600 timed tasks and another 1,600 tasks for memory
sampling. The highest sampled private memory rose by 480 KiB. Brief peaks
between task completions can go unobserved.

| Schedule seed | Rounds where v2.0.2 finished sooner | Median time ratio | 95% bootstrap interval |
| --- | ---: | ---: | ---: |
| 375923 | 22/40 | 0.949 | 0.925–1.023 |
| 887419 | 24/40 | 0.978 | 0.953–1.024 |

This test divides v2.0.2 time by v2.0.1 time within each round. A ratio
below 1 favors v2.0.2. Each interval uses 10,000 resamples of that
schedule's paired ratios. The ten-session test below reports speedup
with the versions in the opposite order.

Inspect the [observations](warm/observations.jsonl.gz) and [report](warm/report.json).
Use the [paired runner](../../../scripts/compare_builds.py) to replay the
workload or the test suite to check both ZIP hashes against the package records.

```sh
python -B scripts/compare_builds.py --replay docs/results/v2.0.2/warm/observations.jsonl.gz
python -B scripts/test_compare_builds.py
```

### Ten concurrent JavaScript opens

![Median reply times for ten simultaneous local pages. The final verified reply arrived at 108.3 ms in v2.0.1 and 51.7 ms in v2.0.2.](startup/tabs.svg)

The [paired test](../../../benchmarks/compat/STARTUP.md) compared the
[v2.0.1 ZIP](../v2.0.1/packages.json) and [v2.0.2 ZIP](packages.json)
in 30 pairs. Each worker started in a fresh MCP process, opened ten
sessions concurrently on loopback and exited before the next worker began.
The first version alternated between pairs. There were no discarded warm-ups.
Each build completed 1,800 checks and
900 verified requests.

| Elapsed time | v2.0.1 median (ms) | v2.0.2 median (ms) | Paired savings (ms) [95% interval] | Paired ratio [95% interval] |
| --- | ---: | ---: | ---: | ---: |
| Barrier to final open | 108.326 | 51.741 | 52.186 [44.175, 73.831] | 2.136× [1.906, 2.503] |
| Dispatch to final open | 129.399 | 80.548 | 51.299 [32.568, 67.190] | 1.665× [1.423, 1.913] |
| Process launch to final open | 186.550 | 129.288 | 44.445 [26.760, 77.006] | 1.393× [1.194, 1.581] |
| All checks | 240.258 | 179.432 | 59.102 [40.589, 101.635] | 1.359× [1.195, 1.549] |

The primary clock starts when all ten HTTP responses can be released and
ends after the tenth verified reply. It includes local delivery and decoding.
The last row starts at dispatch and covers all six phases through release.
Savings subtract v2.0.2 from v2.0.1 within each pair. Ratios divide v2.0.1
by v2.0.2 within each pair. The last two columns show the medians of those
paired values and 95% bootstrap intervals from 10,000 resamples.

The paired opening interval favors v2.0.2 on this workload.
The median opening ratio was 2.249× with v2.0.1
first and 2.023× with v2.0.2 first. Host load,
warm system caches and sample size can affect both estimates.

The v2.0.2 process finished opening all ten sessions sooner in all 30 pairs.
Median private commit just after the last open was **18.71 MiB** on v2.0.1
and **15.27 MiB** on v2.0.2. Median paired savings were **3.36 MiB**
with a 95% bootstrap interval of **3.02 to 3.75 MiB**. This sample covers
ten live sessions. The separate browser comparison sampled a different
workload after each task.

The workstation also ran endurance trials. The two Windows measurements
use different clocks. Only the paired test synchronizes the first response
of each session and alternates the two versions on the same workload.

Inspect the [raw opens](startup/opens.jsonl) and [paired report](startup/report.json).
Replay the records against both published executable digests with

```sh
python -B scripts/compare_startup.py --replay docs/results/v2.0.2/startup --baseline-sha256 3fceefcf1365c06cdff86839d378deca591e58eb7b3944e6770973e24dd6dbc1 --candidate-sha256 2c784dfbc1297a46794da65a2b3da401746c9ccc2ce6f5bf9dec7ecfc3aef349
```
