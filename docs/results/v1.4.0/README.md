# DashDOM v1.4.0 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52627357878) published [v1.4.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.4.0)
from [commit 6d44aaa](https://github.com/DattaDhebe/dashdom/commit/6d44aaa19216586ead14017d3649cdb78b70a8a7). The [crawl guide](../../CRAWLING.md)
covers path boundaries, adaptive pacing and resumable exports. The
[full and changed-only checks](../engine-1638528/#recovering-a-crawl)
produced byte-identical results for all three formats after interruption.

The [candidate workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52623894501) passed on six native hosts.
Its [Linux x64 job](https://github.com/DattaDhebe/dashdom/actions/runs/52623894501/job/162845020292) passed 987 URL
cases and 57 scripted workflows. Both Playwright clients passed 116 of 117
paired operations. The remaining check asks for a protected attribute.
The [Windows crawl fixture](crawl-windows.json) compared the same source
commit in a local GNU debug build with Chrome, Edge and Firefox. All
matched the expected order, depths and pre-script and live headings on
eight pages. The harness applied the crawl rules to the browser DOMs.

The [worker controls](../../../integrations/isolation/) differ by OS.
The [independent review](../../../integrations/isolation/REVIEW.md) is
pending.

## Packages and upgrades

All [29 GitHub release files](packages.json) matched their published digests. The five
native binaries matched the executable hashes in the runner reports,
the npm archive, the MCP bundle and the five Python wheels. The
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.4.0)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52631299991) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52631300149) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52631299958) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v1.3.0 and upgraded
to v1.4.0 offline using the npm archive and the Python wheel. Both
reported the expected versions. The wheel installed the exact executable
from the native ZIP.

### Verify a local copy

Use Python 3.11 or later from a checkout with the v1.4.0 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v1.4.0)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.4.0)
as `registry.json` alongside a `downloads` directory containing all assets.
Run the [offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v1.4.0/hosted.json registry.json --check docs/results/v1.4.0/packages.json
```

The checker compares the local Git tag with the measured commit, verifies
every download against the GitHub metadata and checksum files, and checks
the packaged executables against the CI measurements. It reads archives
without running any of their contents. These are consistency checks.
Independent signature verification remains on the roadmap.

## Hosted process measurements

![Five starts per runner with medians, idle memory and executable sizes](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52627357878/job/162856763618) | 3.39 | 9.20 | 11.10 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52627357878/job/162856763595) | 3.67 | 7.78 | 10.10 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52627357878/job/162856763669) | 20.20 | 4.03 | 10.68 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52627357878/job/162856763472) | 9.91 | 6.14 | 10.52 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52627357878/job/162856763539) | 7.05 | 7.87 | 11.21 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52627357878/job/162856763121) | 11.36 | 9.29 | 10.10 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) measure startup through MCP initialization
and tool discovery. Idle memory is RSS on Linux and macOS and working set
on Windows, 200 ms later without a page loaded. MB uses decimal units.
Five runners started in under 20 ms at the median. Intel macOS recorded
**20.20 ms**, missing the target by 0.20 ms. Its five starts ranged from
18.24 to 22.84 ms. Median idle memory stayed under 20 MB on every runner
and each executable was under 15 MB. These measurements come from shared
hosts and can vary between runs.

Regenerate with `python scripts/render_hosted.py docs/results/v1.4.0`.
Add `--check` to compare the chart and table with the saved samples.

## Separate development measurements

The [Windows comparison](../engine-1638528/) used optimized GNU source
build `1638528`. Its 20-task median was 190.5 ms and highest sampled
private memory was 7.7 MiB. The downloadable Windows build uses MSVC.
The [Playwright matrix](../playwright/) measures 117 local operations.
The [100-site study](../web-reads/) measures public reads and does not
establish the 90% website compatibility target.
