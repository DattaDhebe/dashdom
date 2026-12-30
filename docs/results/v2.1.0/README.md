# DashDOM v2.1.0 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945) built
[v2.1.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.0) from
[e3e76ec](https://github.com/DattaDhebe/dashdom/commit/e3e76ec0188861af3aff173d953c8974437f93cb).
The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52796117747) and tagged builds produced
matching executable hashes on [**6 of 6 platforms**](../rebuilds/v2.1.0/comparison.json).
The [stability commitment](../../STABILITY.md) covers the core CLI and MCP interfaces.

The [concurrent opening comparison](#ten-concurrent-javascript-opens) measures
local JavaScript sessions on Windows. [Public website studies](../web-reads/)
are separate. These local results cannot establish 90% website compatibility.

The [worker controls](../../../integrations/isolation/) vary by operating system.
Comprehensive sandboxing and independent review remain open. These studies
do not measure dedicated hardware or public network performance.

## Packages and upgrades

The [package record](packages.json) lists 30 GitHub release files.
Its five executable hashes match the hosted measurements. See the
[upgrade guide](../../MIGRATION.md#upgrade-to-210) for the CLI and MCP contract.

The archive checks matched all 30 downloads against their published
digests and the five native executables against the npm archive, MCP bundle
and Python wheels. The MCP Registry bundle digest matched. The Windows ZIP
passed the [1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

On Windows x64 the offline npm and Python wheel upgrades from v2.0.2
installed the v2.1.0 ZIP executable byte for byte. The installed Python and
Node.js clients passed their local SDK checks.

- The [installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52801339723) covers Python wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52801339725) covers Linux x64 and ARM64 images and a shared tag.
- The [public installation workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52801339737) covers Homebrew, Scoop and both Linux image architectures.

### Verify a local copy

Use Python 3.11 or later with a checkout containing the v2.1.0 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v2.1.0)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/2.1.0) as
`registry.json`. Place every release asset in `downloads`. Run the
[offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v2.1.0/hosted.json registry.json --check docs/results/v2.1.0/packages.json
```

The checker compares the local tag with the measured commit, verifies
download hashes and reads packaged executables without running them.
Check the signing workflows and source revisions separately.

### Build provenance

The [source record](provenance.json) identifies the tag commit for 15
primary files, including the CycloneDX inventory. The installer and image workflows used [main at c2b79c5](https://github.com/DattaDhebe/dashdom/commit/c2b79c53266fc80011c7c6b04fd18f2a45655f20) for 11 installer files and four image files.
The image attestations cover the downloadable
archives and checksums. Separate OCI registry references are outside their scope.
Follow the [attestation checks](../../DEVELOPMENT.md#check-the-published-downloads)
to verify each file against its workflow.

## Hosted process measurements

![Launch times, idle memory and executable sizes for all six runners](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253659) | 2.57 | 9.92 | 11.90 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253694) | 3.74 | 8.28 | 10.82 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253663) | 12.19 | 4.23 | 11.54 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253611) | 10.25 | 6.34 | 11.34 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253606) | 8.26 | 8.08 | 12.13 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253146) | 13.49 | 9.35 | 10.93 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) measure launch through MCP initialization
and tool discovery. Each row gives the median startup time and idle memory
over five launches. Idle memory was sampled after 200 ms with no open
page. Linux and macOS report RSS. Windows reports working set. MB is decimal.
The targets require startup below 20 ms, idle memory below 20 MB and
an executable smaller than 15 MB. All six runners met all three targets.
Shared runner load varies.

Run `python -B scripts/render_hosted.py docs/results/v2.1.0 --check`
to compare the chart and table with the samples.

## Script recovery checks

The [Windows ZIP and five reference browsers](recovery.json) passed all
60 checks on the [five local pages](../recovery/). DashDOM ran with and
without script recovery. Chrome for Testing, Edge, Brave, Playwright Firefox
and Playwright WebKit each ran with scripts disabled and enabled. Three
strict DashDOM controls require a read to stop on a script error.
These cases contribute no public website successes.

Run `python -B scripts/check_crawl_recovery.py --verify-release 2.1.0`
to check the executable digest, fixtures and outcomes.

## Script limits and module recovery

The [previous Windows ZIP](script-limits-baseline.json) and the
[v2.1.0 ZIP](script-limits.json) ran the same five local pages.
The first four require an exact ordered result from every inline script.
The fifth throws a TypeError after top-level `await` and relies on a
separate module to finish the result.

| Page | Both strict, 64 | v2.0.2 recovery, 64 | v2.1.0 recovery, 96 |
| --- | --- | --- | --- |
| 64 scripts | Read | Read | Read |
| 80 scripts | Stopped | Stopped | Read |
| 96 scripts | Stopped | Stopped | Read |
| 97 scripts | Stopped | Stopped | Stopped |
| Module after await | Stopped | Stopped | Partial read |

The 97-script failure is intentional. The partial read produced the expected
text with one exception. Across these cases, the v2.1.0 opt-in configuration
returned four expected results. The comparison changes both the version
and the configuration. Strict behavior stayed the same. Chrome for Testing,
Edge, Brave, Playwright Firefox and Playwright WebKit returned the expected
scripted text on all five cases and passed the static controls.

Run `python -B scripts/check_script_limits.py` to check the records against
both [published packages](packages.json) and the [local fixture definitions](../../../benchmarks/compat/script_limits.py).
Use `--zips OLD.zip NEW.zip` to verify the actual Windows files as well.
See [script count per page](../../CRAWLING.md#script-count-per-page) for
the other limits.

## Three public pages

The [Linux study](https://github.com/DattaDhebe/dashdom/actions/runs/52796117701)
used [the same source revision](https://github.com/DattaDhebe/dashdom/commit/e3e76ec0188861af3aff173d953c8974437f93cb)
for each setting. The [previous 100-page study](../web-reads/988061b.json)
identified three pages that exceeded the 64-script limit before any script
request. At 64, all three stopped again. Raising the limit to 256 yielded
two initialized pages and **zero clean matches**.

| Site | Eligible scripts at 256 | Result at 256 | Blocked sources | Exceptions |
| --- | ---: | --- | ---: | ---: |
| Next.js | 86 | Partial match, already in the HTML | 22 | 6 |
| CERN | 94 | JavaScript failure | 56 | 22 |
| USGS | 77 | Expected text missing | ≥64 | 0 |

Both runs enabled recovery. Each page used all eight allowed script requests
at the higher limit. The blocked-source counter saturates at 64. The two
visits used fresh responses at least 60 seconds apart, so response changes
can affect the comparison. These selected cases add no observations to the
100-page score. See the [frozen plan](../../../benchmarks/compat/SCRIPT_COUNTS.md)
and [six classified attempts](script-counts.json).

## Windows ZIP comparison

The [Windows replay](../release-windows/#v210) compares this x64 ZIP
with five reference browsers. DashDOM took **69.5 ms**
at the median and **92.1 ms** at P95 for 20 local tasks
per warm round. The [timing records](../release-windows/v2.1.0/timing/report.json)
replayed with 1,600 correct answers per browser over 80 rounds.
The timing server recorded 4 connection resets in total.

The separate [memory run](../release-windows/v2.1.0/memory/report.json)
sampled a high of 7.7 MiB of private
memory for DashDOM. Short peaks may be missed. The [session check](../release-windows/v2.1.0/sessions-windows.json)
verified 30 requests across 10 overlapping sessions in one process.
See the [previous ZIP](../release-windows/#v202) for the earlier warm-session study.

The [Playwright matrix](../release-windows/v2.1.0/playwright.json) passed
116 of 117 predefined non-rendering operations in both
Python and Node.js. The `read.all` case requests a protected attribute. The fixed [operation set](../playwright/)
cannot establish full Playwright compatibility.

### Variation between the two schedules

Each schedule contributed 40 rounds. The two schedules used different
seeds and ran at different times. Background load can affect the results.
The combined median and P95 use all 80 rounds.
All six browsers had lower medians in the second schedule. The workstation
also ran background endurance tests, and package verification overlapped
part of the timing run. No schedule was discarded.

| Browser | Seed 375923 median (ms) | Seed 887419 median (ms) | Combined median (ms) | Combined P95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| DashDOM | 78.7 | 60.6 | 69.5 | 92.1 |
| Chrome for Testing | 715.9 | 558.0 | 650.4 | 787.1 |
| Microsoft Edge | 940.6 | 724.4 | 834.8 | 1,064.1 |
| Brave | 900.8 | 696.8 | 791.1 | 1,027.0 |
| Firefox (Playwright) | 965.9 | 742.9 | 840.2 | 1,200.6 |
| WebKit (Playwright) | 590.4 | 410.4 | 513.9 | 674.2 |

The [browser replay](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.0)
divides each browser's combined median by DashDOM's before rounding.
Comparing two six-browser runs from different days cannot isolate the
effect of a change to DashDOM.

### Matched warm sessions

A separate experiment ran both Windows ZIPs on the same host. Each
schedule kept two workers open. After one warm-up, both workers ran
the same 20 local tasks in each of 40 rounds. Each version ran first
in 20 rounds. The memory pass ran separately, one worker at a time,
and reversed the order of versions for the second schedule.

| Windows x64 ZIP | Median per round | P95 per round | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| v2.0.2 | 66.5 ms | 102.1 ms | 8.91 MiB |
| v2.1.0 | 68.2 ms | 94.4 ms | 8.11 MiB |

Each version completed 1,600 timed tasks and another 1,600 tasks for memory
sampling. Short peaks can fall between task completions.

| Schedule seed | Rounds where v2.1.0 finished sooner | Median time ratio | 95% bootstrap interval |
| --- | ---: | ---: | ---: |
| 375923 | 18/40 | 1.012 | 0.962–1.061 |
| 887419 | 21/40 | 0.994 | 0.917–1.042 |

Each paired ratio divides v2.1.0 time by v2.0.2 time. A value below
1 favors v2.1.0. Each interval uses 10,000 resamples of that schedule's
paired ratios. Both intervals include 1. The warm timing difference is inconclusive.
The concurrent opening test below divides in the opposite direction.

Inspect the [observations](warm/observations.jsonl.gz) and [report](warm/report.json).
Replay the [paired workload](../../../scripts/compare_builds.py) and check the
executable hashes against the package records with

```sh
python -B scripts/compare_builds.py --replay docs/results/v2.1.0/warm/observations.jsonl.gz
python -B scripts/test_compare_builds.py
```

### Ten concurrent JavaScript opens

![Median reply times for ten simultaneous local pages. The final verified reply arrived at 16.8 ms in v2.0.2 and 16.6 ms in v2.1.0.](startup/tabs.svg)

The [paired test](../../../benchmarks/compat/STARTUP.md) compared the
[v2.0.2 ZIP](../v2.0.2/packages.json) and [v2.1.0 ZIP](packages.json)
in 30 pairs. Each worker started in a fresh MCP process, opened ten
sessions concurrently on loopback and exited before the next worker began.
The first version alternated between pairs. There were no discarded warm-ups.
Each build completed 1,800 checks and
900 verified requests.

| Elapsed time | v2.0.2 median (ms) | v2.1.0 median (ms) | Paired savings (ms) [95% interval] | Paired ratio [95% interval] |
| --- | ---: | ---: | ---: | ---: |
| Barrier to final open | 16.784 | 16.645 | 0.140 [-1.377, 1.936] | 1.010× [0.923, 1.128] |
| Dispatch to final open | 26.535 | 24.324 | 1.110 [-0.658, 3.294] | 1.052× [0.970, 1.153] |
| Process launch to final open | 38.664 | 36.267 | 1.428 [-0.588, 5.555] | 1.040× [0.983, 1.148] |
| All checks | 55.525 | 53.318 | 1.477 [-0.769, 5.517] | 1.027× [0.985, 1.107] |

The primary clock starts when all ten HTTP responses can be released and
ends after the tenth verified reply. It includes local delivery and decoding.
The last row starts at dispatch and covers all six phases through release.
Savings subtract v2.1.0 from v2.0.2 within each pair. Ratios divide v2.0.2
by v2.1.0 within each pair. The last two columns show the medians of those
paired values and 95% bootstrap intervals from 10,000 resamples.

The paired interval includes 1, so the opening result is inconclusive.
The median opening ratio was 1.043× with v2.0.2
first and 1.009× with v2.1.0 first. Host load,
warm system caches and sample size can affect both estimates.

Inspect the [raw opens](startup/opens.jsonl) and [paired report](startup/report.json).
Replay the records against both published executable digests with

```sh
python -B scripts/compare_startup.py --replay docs/results/v2.1.0/startup --baseline-sha256 2c784dfbc1297a46794da65a2b3da401746c9ccc2ce6f5bf9dec7ecfc3aef349 --candidate-sha256 4f6000663065b32b16ce29e09d5e0c00f4a2625dba9c03311042db8934dd574d
```
