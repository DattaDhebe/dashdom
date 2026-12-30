# DashDOM v1.5.0 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52700671026)
published [v1.5.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.5.0)
from [42b5fab](https://github.com/DattaDhebe/dashdom/commit/42b5fab74cb83340b2cc821922960bcc943c0bc6).
The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52696964381)
and tagged builds passed on six platforms. The two Python schedulers
cover [bounded parallel reads](../../../integrations/clients/READ_POOL.md)
and [per-domain crawl limits](../../../integrations/clients/CRAWL_POOL.md).
The CLI and 22 MCP tools retain the [1.x contract](../../STABILITY.md).

The [worker controls](../../../integrations/isolation/) depend on
the operating system and deployment. Independent review remains pending.
The [Playwright comparison](../playwright/) passed 116 of 117 operations
in Python and Node.js. The remaining operation requests a protected
attribute. The [100-site audit](../web-reads/) does not establish 90%
website compatibility.

## Packages and upgrades

All [29 GitHub release files](packages.json) matched their published digests. The five
native binaries matched the executable hashes in the runner reports,
the npm archive, the MCP bundle and the five Python wheels. The
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.5.0)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52707285131) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52707284927) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52707284848) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v1.4.0 and upgraded
to v1.5.0 offline using the npm archive and the Python wheel. Both
reported the expected versions. Both installed the exact executable
from the native ZIP.

### Verify a local copy

Use Python 3.11 or later from a checkout with the v1.5.0 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v1.5.0)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.5.0)
as `registry.json` alongside a `downloads` directory containing all assets.
Run the [offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v1.5.0/hosted.json registry.json --check docs/results/v1.5.0/packages.json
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
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52700671026/job/163099029216) | 2.79 | 9.29 | 11.17 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52700671026/job/163099029199) | 3.69 | 7.85 | 10.17 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52700671026/job/163099029307) | 10.76 | 4.01 | 10.75 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52700671026/job/163099029284) | 15.11 | 6.14 | 10.59 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52700671026/job/163099028794) | 10.74 | 7.91 | 11.31 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52700671026/job/163099029212) | 13.93 | 9.36 | 10.18 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) cover launch through MCP initialization and
tool discovery. Median startup ranged from **2.79 to 15.11 ms**.
Each runner met the 20 ms startup, 20 MB idle and 15 MB executable
thresholds. Idle memory was measured after 200 ms without a page open.
It uses RSS on Linux and macOS and working set on Windows. MB is decimal.
These shared-runner measurements can vary with load.

Regenerate with `python scripts/render_hosted.py docs/results/v1.5.0`.
Add `--check` to compare the chart and table with the saved samples.

## Separate development measurements

The [Windows comparison](../engine-991a76e/) used an optimized GNU build
of the engine before the version change. The release ZIP uses MSVC.
The 20-task median was 172.2 ms. The highest sampled private memory
was 7.1 MiB in a separate trial. All six browsers returned 1,600 correct
answers each. Playwright Firefox took 24.4× as long at the median and
its 95th percentile exceeded 11 seconds. Latency, memory, Chrome and
Edge missed their proposed targets.

[Four workers](../engine-991a76e/#concurrent-sessions-and-connections)
passed 1,000 sessions in ten rounds of 100. The
[first endurance trial](../engine-5c0e7ed/#endurance) on an earlier
build stopped after two failed revisits in round 413. A full day and the
[300-workflow study](../../../benchmarks/compat/ROSTER.md) remain open.
