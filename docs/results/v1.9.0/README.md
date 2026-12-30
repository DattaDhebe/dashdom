# DashDOM v1.9.0 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715) published
[v1.9.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.9.0) from
[0712d4d](https://github.com/DattaDhebe/dashdom/commit/0712d4da8eaa5a8d6d3126bba9fe502fe54b84f4).
The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52743057995) and tagged builds passed on six platforms.
The full server retained its [22-tool MCP contract](../../STABILITY.md).

The [migration guide](../../MIGRATION.md) covers client shutdown and
crawl recovery. One Windows development build completed a thousand
sessions, with 100 active at a time. This short run cannot establish
seven-day availability. The independent review and 1,000-workflow
study remain open.

The [worker controls](../../../integrations/isolation/) vary by
operating system. Independent review remains pending. The
[Playwright comparison](../playwright/) passed 116 of 117 operations
in both Python and Node.js. The remaining check requested a protected
attribute. The [100-site audit](../web-reads/) does not establish 90%
website compatibility.

## Packages and upgrades

All [30 GitHub release files](packages.json) matched their published digests. The five
native binaries matched the executable hashes in the runner reports,
the npm archive, the MCP bundle and the five Python wheels. The
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.9.0)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52747494717) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52747494854) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52747494819) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v1.8.0 and upgraded
to v1.9.0 offline using the npm archive and the Python wheel. Both
reported the expected versions. Both installed the exact executable
from the native ZIP.
The Windows SDK upgrade check then loaded the installed Python and
Node clients and exercised them against local fixtures.

### Verify a local copy

Use Python 3.11 or later from a checkout with the v1.9.0 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v1.9.0)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.9.0)
as `registry.json` alongside a `downloads` directory containing all assets.
Run the [offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v1.9.0/hosted.json registry.json --check docs/results/v1.9.0/packages.json
```

The checker compares the local Git tag with the measured commit, verifies
every download against the GitHub metadata and checksum files, and checks
the packaged executables against the CI measurements. It reads archives
without running any of their contents. These are consistency checks.
Verify the signing workflow and source revision in a separate step.

### Build provenance

A [separate GitHub job](https://github.com/DattaDhebe/dashdom/actions/runs/52748496942)
downloaded all 30 published files and verified the SHA-256 digests and
signing provenance of each file. All five [SDK upgrade jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52748496894)
also passed on Windows x64, Linux x64 and ARM64, and macOS x64 and ARM64.

The tag workflow signed the 15 primary downloads, including the
CycloneDX inventory. The [installer](https://github.com/DattaDhebe/dashdom/actions/runs/52747494717) and
[image export](https://github.com/DattaDhebe/dashdom/actions/runs/52747494854) workflows used
[212f203](https://github.com/DattaDhebe/dashdom/commit/212f2039fdb59d6d1f527998ab04c79d92e26311) on main
to sign 11 installer files and four image files. Each job verified its
files against the signature bundle before upload. The image signatures
cover the downloadable tar files and checksum files. They do not
cover the separate OCI registry references.

The [source revisions](provenance.json) and [file digests](packages.json)
let you [check the 30 public downloads](../../DEVELOPMENT.md#check-the-published-downloads).
Compare the [candidate and release builds](../rebuilds/v1.9.0/) separately.

## Hosted process measurements

![Launch times, idle memory and executable sizes for all six runners](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385320) | 4.20 | 9.59 | 11.87 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385767) | 3.84 | 8.34 | 10.76 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385718) | 14.71 | 4.22 | 11.50 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385825) | 7.59 | 6.32 | 11.30 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385664) | 10.49 | 7.98 | 12.10 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385827) | 10.83 | 9.47 | 10.90 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) cover launch through MCP initialization and
tool discovery. Median startup ranged from **3.84 to 14.71 ms**.
All six runners met the targets for startup, idle memory and executable size.
The thresholds are 20 ms for startup, 20 MB at idle and 15 MB on disk.
Idle samples were taken after 200 ms with no page open. They measure
RSS on Linux and macOS and working set on Windows. MB is decimal.
Shared runner load varies.

Run `python -B scripts/render_hosted.py docs/results/v1.9.0 --check`
to compare the chart and table with the samples.

## Separate development measurements

The [Windows comparison](../engine-8fd8e8d/) used an optimized GNU build
before the release version change. The Windows ZIP uses MSVC. DashDOM
took 107.6 ms for 20 tasks at the median. Chrome took 9.6× as long,
Edge 13.4× and Playwright Firefox 16.2×. All six browsers returned
1,600 correct answers each. DashDOM reached 7.9 MiB of sampled private
memory in a separate trial. The shared machine limits cross-run comparisons.

[Four workers](../engine-8fd8e8d/#concurrent-sessions-and-connections)
passed 1,000 sessions in ten rounds of 100. A
[previous endurance attempt](../engine-5c0e7ed/#endurance) on an earlier
build stopped after two failed revisits in round 413. Short tests cannot
establish sustained operation or replace the
[300-workflow study](../../../benchmarks/compat/ROSTER.md).
