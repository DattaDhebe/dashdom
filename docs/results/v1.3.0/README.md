# DashDOM v1.3.0 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52615216472) published [v1.3.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.3.0)
from [commit a74b291](https://github.com/DattaDhebe/dashdom/commit/a74b291430cdb6221368179d6916c018294e170e). The [source broker](../../../integrations/isolation/)
adds site assignments, disposable workflows, tool permissions and redacted
decision logs. The native CPU and filesystem controls vary by operating
system. The [review scope](../../../integrations/isolation/REVIEW.md)
describes work still awaiting independent assessment.

## Packages and upgrades

All 29 GitHub release files matched their published digests. The five
native binaries matched the executable hashes in the runner reports,
the npm archive, the MCP bundle and the five Python wheels. The
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.3.0)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52618666838) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52618667073) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52618666827) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v1.2.1 and upgraded
to v1.3.0 offline using the npm archive and the Python wheel. Both
reported the expected versions. The wheel installed the exact executable
from the native ZIP.

## Hosted process measurements

![Five starts per runner with medians, idle memory and executable sizes](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52615216472/job/162815408578) | 3.88 | 8.86 | 10.76 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52615216472/job/162815408597) | 3.58 | 7.58 | 9.77 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52615216472/job/162815408038) | 14.78 | 3.96 | 10.33 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52615216472/job/162815408624) | 11.22 | 5.93 | 10.15 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52615216472/job/162815408584) | 9.59 | 7.84 | 10.86 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52615216472/job/162815408779) | 8.78 | 9.27 | 9.77 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) measure startup through MCP initialization
and tool discovery. Idle memory is RSS on Linux and macOS and working set
on Windows, 200 ms later without a page loaded. MB uses decimal units.
Each runner met the checks of median startup under 20 ms, median idle
memory under 20 MB and an unpacked binary under 15 MB. Shared hosts
can vary between runs.

Regenerate with `python scripts/render_hosted.py docs/results/v1.3.0`.
Add `--check` to compare the chart and table with the saved samples.

## Separate development measurements

The [Windows comparison](../engine-20b7a85/) used optimized GNU source
build `20b7a85`. Its 20-task median was 106.2 ms and highest sampled
private memory was 7.9 MiB. The downloadable Windows build uses MSVC.
The [Playwright matrix](../playwright/) measures 117 local operations.
The [100-site study](../web-reads/) measures public reads and does not
establish the 90% website compatibility target.
