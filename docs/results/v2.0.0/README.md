# DashDOM v2.0.0 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105) published
[v2.0.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.0) from
[89a3f59](https://github.com/DattaDhebe/dashdom/commit/89a3f598b6b4fa348efd0a59db66ef29e687c2f9).
The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52748824353) and tagged builds passed on six platforms.
The full server retained its [22-tool MCP contract](../../STABILITY.md).

The [Windows legacy check](legacy-windows.json) and [legacy replay](../../STABILITY.md#replay-the-v100-clients)
exercise the original v1.0.0 Python and Node clients against the
extracted executable. The [500-session test](../static-sessions/)
used 20 native workers on a single Windows machine. That trial used
static loopback pages with JavaScript disabled. Interactive multi-host
workloads and 95% website compatibility remain unverified.

The [public read study](../web-reads/#v20-preview) recorded 18 clean
matches and 33 partial matches on 100 sites. All 51 expected phrases
were already in the HTML. It cannot measure how often a browser
successfully completes an interaction or reveals new text with JavaScript.

The [local journal](../../../integrations/cluster/#recover-a-stopped-queue)
restores pending work after an operator stops the previous workers.
An abrupt-exit test confirmed that a new coordinator did not repeat a
claimed job. Cross-host failover remains untested.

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
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/2.0.0)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52753419144) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52753418957) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52753419094) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v1.9.0 and upgraded
to v2.0.0 offline using the npm archive and the Python wheel. Both
reported the expected versions. Both installed the exact executable
from the native ZIP.
The Windows SDK upgrade check then loaded the installed Python and
Node clients and exercised them against local fixtures.

### Verify a local copy

Use Python 3.11 or later from a checkout with the v2.0.0 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v2.0.0)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/2.0.0)
as `registry.json` alongside a `downloads` directory containing all assets.
Run the [offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v2.0.0/hosted.json registry.json --check docs/results/v2.0.0/packages.json
```

The checker compares the local Git tag with the measured commit, verifies
every download against the GitHub metadata and checksum files, and checks
the packaged executables against the CI measurements. It reads archives
without running any of their contents. These are consistency checks.
Verify the signing workflow and source revision in a separate step.

### Build provenance

A [separate GitHub job](https://github.com/DattaDhebe/dashdom/actions/runs/52754471812)
downloaded all 30 published files and verified the SHA-256 digests and
signing provenance of each file. All five [SDK upgrade jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52754471841)
also passed on Windows x64, Linux x64 and ARM64, and macOS x64 and ARM64.

The tag workflow signed the 15 primary downloads, including the
CycloneDX inventory. The [installer](https://github.com/DattaDhebe/dashdom/actions/runs/52753419144) and
[image export](https://github.com/DattaDhebe/dashdom/actions/runs/52753418957) workflows used
[8029141](https://github.com/DattaDhebe/dashdom/commit/8029141ead8bbb948649df75f53d966f3616a5f4) on main
to sign 11 installer files and four image files. Each job verified its
files against the signature bundle before upload. The image signatures
cover the downloadable tar files and checksum files. They do not
cover the separate OCI registry references.

The [source revisions](provenance.json) and [file digests](packages.json)
let you [check the 30 public downloads](../../DEVELOPMENT.md#check-the-published-downloads).
Compare the [candidate and release builds](../rebuilds/v2.0.0/) separately.

## Hosted process measurements

![Launch times, idle memory and executable sizes for all six runners](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310177) | 2.81 | 9.83 | 11.87 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310319) | 3.74 | 8.21 | 10.76 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310367) | 13.18 | 4.24 | 11.50 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310285) | 7.56 | 6.47 | 11.31 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310216) | 6.41 | 8.03 | 12.10 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267309853) | 8.86 | 9.36 | 10.90 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) cover launch through MCP initialization and
tool discovery. Median startup ranged from **2.81 to 13.18 ms**.
All six runners met the targets for startup, idle memory and executable size.
The thresholds are 20 ms for startup, 20 MB at idle and 15 MB on disk.
Idle samples were taken after 200 ms with no page open. They measure
RSS on Linux and macOS and working set on Windows. MB is decimal.
Shared runner load varies.

Run `python -B scripts/render_hosted.py docs/results/v2.0.0 --check`
to compare the chart and table with the samples.

## Released Windows executable

The [Windows x64 trial](../release-windows/#v200) used the published
ZIP with the fixed local workload. The replay verifies matching file
digests across the timing, memory, session, package and runner records.

## Separate development measurements

The [Windows comparison](../engine-4275478/) used an optimized GNU build
before the release version change. The Windows ZIP uses MSVC. DashDOM
took 107.0 ms for 20 tasks at the median. Chrome took 10.3× as long,
Edge 13.5× and Playwright Firefox 16.2×. All six browsers returned
1,600 correct answers each. DashDOM reached 8.0 MiB of sampled private
memory in a separate trial. The shared machine limits cross-run comparisons.

[Four workers](../engine-4275478/#concurrent-sessions-and-connections)
passed 1,000 sessions in ten rounds of 100. A
[previous endurance attempt](../engine-5c0e7ed/#endurance) on an earlier
build stopped after two failed revisits in round 413. Short tests cannot
establish sustained operation or replace the
[300-workflow study](../../../benchmarks/compat/ROSTER.md).
