# DashDOM v1.1.0 verification

The [tag workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52588433756)
built the [release](https://github.com/DattaDhebe/dashdom/releases/tag/v1.1.0)
from [844a3bb](https://github.com/DattaDhebe/dashdom/commit/844a3bbc00127656a0607067720e5547e08e866e).
The five packaged executables match the hashes in the runner measurements,
npm archive and MCP bundle. The [MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/1.1.0)
lists the verified bundle digest. On Windows we extracted the official
x64 ZIP and checked CLI reads, crawling, diagnostic output and all 22
MCP tools using the [1.x contract test](../../../scripts/check_v1_contract.py).

We downloaded all 29 release files and verified their GitHub digests.
The five wheels contain the same executables as their platform archives.

- [Installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52593591755) built Python wheels, Debian and RPM packages and a WinGet manifest archive.
- [Container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52593591831) checked the Linux x64 and ARM64 images and published their shared tag.
- [Public installation tests](https://github.com/DattaDhebe/dashdom/actions/runs/52593591788) exercised Homebrew, Scoop and both Docker architectures.

On Windows x64, separate local npm and Python environments installed
the v1.0.0 archive and wheel and then upgraded to v1.1.0 offline.
Both reported the expected versions before and after. The upgraded wheel
executable matched the SHA-256 digest of the extracted Windows executable.

The first Intel Mac run reported a [page initialization failure](https://github.com/DattaDhebe/dashdom/actions/runs/52588433756/job/162723314438)
in a JavaScript event listener test. A rerun of the same commit passed.
The cause of that one failure is unconfirmed.

## Hosted process measurements

![Five startup measurements per runner with median startup, idle memory and executable size](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52588433756/job/162723314377) | 3.88 | 8.95 | 10.71 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52588433756/job/162723314316) | 3.59 | 7.51 | 9.71 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52588433756/job/162731028689) | 11.25 | 3.97 | 10.28 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52588433756/job/162723314210) | 9.64 | 5.85 | 10.10 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52588433756/job/162723314326) | 10.08 | 7.74 | 10.78 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52588433756/job/162723313731) | 11.17 | 9.10 | 9.71 |

\* Windows ARM64 is a CI check. The Windows download targets x64.

Startup covers process launch through MCP initialization and tool discovery.
Idle memory uses the resident set on Linux and macOS and the working set
on Windows, 200 ms after startup without a page loaded. The last column
counts the unpacked executable. MB uses decimal units. All six runners
met the process checks of under 20 ms median startup, 20 MB median idle
memory and 15 MB per executable. These shared-host samples cannot establish
speed relative to another browser or memory use during automation.

[All 30 samples and digests](hosted.json) come from the tagged jobs above.
Regenerate the graphic with `python scripts/render_hosted.py` and verify
the SVG and table with `python scripts/render_hosted.py --check`.

## Separate development measurements

The [Windows comparison](../engine-5fd2016/) used a GNU development
build of [5fd2016](https://github.com/DattaDhebe/dashdom/commit/5fd2016)
and measured 142.9 ms per 20 tasks and 8.4 MiB sampled private memory.
Both exceed the proposed release targets of 75 ms and 7 MiB.
Those figures describe that earlier build on one host.

The [100-site workflow](../web-reads/) distinguishes successful reads
from partial results and unavailable pages. Its opt-in recovery run found
16 clean reads and 32 partial reads. All 48 were already present in the
original HTML. The 90% website compatibility target remains unmet.
