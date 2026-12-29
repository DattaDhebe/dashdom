# DashDOM v1.2.1 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429) published [v1.2.1](https://github.com/DattaDhebe/dashdom/releases/tag/v1.2.1)
from [commit 3bb95b1](https://github.com/DattaDhebe/dashdom/commit/3bb95b1b2c6328e63720a42c330c8356d355f832). This is the first published
1.2 package. The [v1.2.0 tag](https://github.com/DattaDhebe/dashdom/actions/runs/52601347819) stopped during a frame
test. The [fix](https://github.com/DattaDhebe/dashdom/commit/3bb95b1b2c6328e63720a42c330c8356d355f832) changes when the bridge closes old
child sessions after an edit triggers a same-URL submission.

## Packages and upgrades

All 29 GitHub release files matched their published digests. The five
native binaries matched the executable hashes in the runner reports,
the npm archive, the MCP bundle and the five Python wheels. The
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.2.1)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52608959286) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52608959375) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52608959161) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v1.1.0 and upgraded
to v1.2.1 offline using the npm archive and the Python wheel. Both
reported the expected versions. The wheel installed the exact executable
from the native ZIP.

The [first Intel Mac job](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429/job/162774055839) failed while setting
up JavaScript for a French pagination test. A [retry](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429/job/162782785707)
of the same commit passed. The original log did not establish the cause.

## Hosted process measurements

![Five starts per runner with medians, idle memory and executable sizes](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429/job/162774056401) | 3.75 | 8.94 | 10.75 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429/job/162774056135) | 3.46 | 7.59 | 9.77 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429/job/162782785707) | 14.97 | 3.96 | 10.32 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429/job/162774056553) | 12.74 | 5.88 | 10.13 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429/job/162774056388) | 7.49 | 7.86 | 10.83 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52603173429/job/162774056435) | 11.05 | 9.26 | 9.76 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) measure startup through MCP initialization
and tool discovery. Idle memory is RSS on Linux and macOS and working set
on Windows, 200 ms later without a page loaded. MB uses decimal units.
Each runner met the checks of median startup under 20 ms, median idle
memory under 20 MB and an unpacked binary under 15 MB. Shared hosts
can vary between runs.

Regenerate with `python scripts/render_hosted.py docs/results/v1.2.1`.
Add `--check` to compare the chart and table with the saved samples.

## Separate development measurements

The [Windows comparison](../engine-cf23c3d/) used optimized GNU source
build `cf23c3d`. Its 20-task median was 163.4 ms and highest sampled
private memory was 7.8 MiB. The downloadable Windows build uses MSVC.
The [Playwright matrix](../playwright/) measures 117 local operations.
The [100-site study](../web-reads/) measures public reads and does not
establish the 90% website compatibility target.
