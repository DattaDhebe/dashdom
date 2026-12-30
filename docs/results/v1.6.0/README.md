# DashDOM v1.6.0 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677) published
[v1.6.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.6.0) from
[b4b6afd](https://github.com/DattaDhebe/dashdom/commit/b4b6afd616adbbe1b488eaa0feec12d5a3988c09).
The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52711051551) and tagged builds passed on six platforms.
The full server retained its [22-tool MCP contract](../../STABILITY.md).

The [API checks](../web-api/) compare successive builds against Chrome,
Edge and Playwright Firefox. All four agreed on 73 of 74 local cases.
In one case Chrome and Edge delivered custom element callbacks in a
different order. The four engines passed the 17 pinned Encoding checks
and separate tests for WebSocket text messages, a dedicated worker and
incremental event delivery.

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
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.6.0)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52725292841) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52725292786) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52725292813) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v1.5.0 and upgraded
to v1.6.0 offline using the npm archive and the Python wheel. Both
reported the expected versions. Both installed the exact executable
from the native ZIP.

### Verify a local copy

Use Python 3.11 or later from a checkout with the v1.6.0 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v1.6.0)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.6.0)
as `registry.json` alongside a `downloads` directory containing all assets.
Run the [offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v1.6.0/hosted.json registry.json --check docs/results/v1.6.0/packages.json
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
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151575811) | 3.28 | 9.62 | 11.61 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576499) | 3.63 | 7.92 | 10.56 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576301) | 12.76 | 4.11 | 11.20 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576290) | 11.95 | 6.08 | 11.04 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576390) | 7.98 | 7.94 | 11.76 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576379) | 11.56 | 9.38 | 10.61 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) cover launch through MCP initialization and
tool discovery. Median startup ranged from **3.28 to 12.76 ms**.
All six runners met the targets for startup, idle memory and executable size.
The thresholds are 20 ms for startup, 20 MB at idle and 15 MB on disk.
Idle samples were taken after 200 ms with no page open. They measure
RSS on Linux and macOS and working set on Windows. MB is decimal.
Shared runner load varies.

Run `python -B scripts/render_hosted.py docs/results/v1.6.0 --check`
to compare the chart and table with the samples.

## Separate development measurements

The [Windows comparison](../engine-679d0c7/) used an optimized GNU build
before the release version change. The Windows ZIP uses MSVC. DashDOM
took 232.5 ms for 20 tasks at the median. Chrome took 8.9× as long,
Edge 10.2× and Playwright Firefox 27.4×. All six browsers returned
1,600 correct answers each. DashDOM reached 8.3 MiB of sampled private
memory in a separate trial. The shared machine limits cross-run comparisons.

[Four workers](../engine-679d0c7/#concurrent-sessions-and-connections)
passed 1,000 sessions in ten rounds of 100. A
[previous endurance attempt](../engine-5c0e7ed/#endurance) on an earlier
build stopped after two failed revisits in round 413. Short tests cannot
establish sustained operation or replace the
[300-workflow study](../../../benchmarks/compat/ROSTER.md).
