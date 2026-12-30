# DashDOM v1.8.0 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482) published
[v1.8.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.8.0) from
[bd87436](https://github.com/DattaDhebe/dashdom/commit/bd87436f01cb4864ca2b4bd2f00bc5b75a5de498).
The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52736710085) and tagged builds passed on six platforms.
The full server retained its [22-tool MCP contract](../../STABILITY.md).

The [optional inspector](../../../integrations/devtools/) records
completed requests, console metadata and bounded DOM samples. Local
Windows checks opened traces in Chrome and Firefox. Process sampling
covers Windows and Linux. OTLP export stays local. The
[history viewer](../../history.html) keeps development comparisons
and hosted release measurements separate.

The [worker controls](../../../integrations/isolation/) vary by
operating system. Independent review remains pending. The
[Playwright comparison](../playwright/) passed 116 of 117 operations
in both Python and Node.js. The remaining check requested a protected
attribute. The [100-site audit](../web-reads/) does not establish 90%
website compatibility.

## Packages and upgrades

All [29 GitHub release files](packages.json) matched their published digests. The five
native binaries matched the executable hashes in the runner reports,
the npm archive, the MCP bundle and the five Python wheels. The
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.8.0)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52741335399) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52741335240) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52741335298) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v1.7.0 and upgraded
to v1.8.0 offline using the npm archive and the Python wheel. Both
reported the expected versions. Both installed the exact executable
from the native ZIP.
The Windows SDK upgrade check then loaded the installed Python and
Node clients and exercised them against local fixtures.

### Verify a local copy

Use Python 3.11 or later from a checkout with the v1.8.0 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v1.8.0)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.8.0)
as `registry.json` alongside a `downloads` directory containing all assets.
Run the [offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v1.8.0/hosted.json registry.json --check docs/results/v1.8.0/packages.json
```

The checker compares the local Git tag with the measured commit, verifies
every download against the GitHub metadata and checksum files, and checks
the packaged executables against the CI measurements. It reads archives
without running any of their contents. These are consistency checks.
Independent signature verification remains on the roadmap.

## Hosted process measurements

![Launch times, idle memory and executable sizes for all six runners](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226198209) | 3.30 | 9.99 | 11.85 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226197990) | 3.84 | 8.27 | 10.76 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226198135) | 13.61 | 4.21 | 11.48 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226197900) | 12.19 | 6.32 | 11.30 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226198011) | 7.50 | 7.95 | 12.09 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226197697) | 11.60 | 9.29 | 10.89 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) cover launch through MCP initialization and
tool discovery. Median startup ranged from **3.30 to 13.61 ms**.
All six runners met the targets for startup, idle memory and executable size.
The thresholds are 20 ms for startup, 20 MB at idle and 15 MB on disk.
Idle samples were taken after 200 ms with no page open. They measure
RSS on Linux and macOS and working set on Windows. MB is decimal.
Shared runner load varies.

Run `python -B scripts/render_hosted.py docs/results/v1.8.0 --check`
to compare the chart and table with the samples.

## Separate development measurements

The [Windows comparison](../engine-113c270/) used an optimized GNU build
before the release version change. The Windows ZIP uses MSVC. DashDOM
took 123.2 ms for 20 tasks at the median. Chrome took 9.7× as long,
Edge 13.2× and Playwright Firefox 16.3×. All six browsers returned
1,600 correct answers each. DashDOM reached 8.1 MiB of sampled private
memory in a separate trial. The shared machine limits cross-run comparisons.

[Four workers](../engine-113c270/#concurrent-sessions-and-connections)
passed 1,000 sessions in ten rounds of 100. A
[previous endurance attempt](../engine-5c0e7ed/#endurance) on an earlier
build stopped after two failed revisits in round 413. Short tests cannot
establish sustained operation or replace the
[300-workflow study](../../../benchmarks/compat/ROSTER.md).
