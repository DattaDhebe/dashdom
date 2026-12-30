# DashDOM v2.0.1 verification

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074) published
[v2.0.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.1) from
[988061b](https://github.com/DattaDhebe/dashdom/commit/988061b09bb71f1d93e01fd607a937331a406894).
The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52761524206) and tagged builds passed on six platforms.
The full server retained its [22-tool MCP contract](../../STABILITY.md).

The [100-site run](../web-reads/#v201-recovery) recorded 16 clean
matches and 48 partial matches. The expected phrase appeared in the
original HTML in all 64 cases. Ten reads stopped on JavaScript failures,
down from 23 in the earlier preview. The wider diagnostics and fresh
responses limit comparisons. No interaction was scored.

[Five deterministic pages](../recovery/) cover healthy reads, startup
listeners, a missing static module import and two late script failures.
The extracted v2.0.1 Windows executable passed all ten strict and recovery
checks. Chrome for Testing, Edge, Brave, Playwright Firefox and WebKit each
passed five static controls and five scripted reads on the same fixtures.
The earlier ZIP failed four recovery checks. These are local tests.

The Windows GNU development build took 42.66 ms at the median to start
and discover tools on a busy local host. Its executable occupied 15.68 MB.
Both exceeded the project thresholds. The Windows download uses MSVC.
The table below records the release workflow measurements separately.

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
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/2.0.1)
lists the same bundle SHA-256. The extracted Windows x64 ZIP passed the
[1.x contract](../../../scripts/check_v1_contract.py) with all 22 MCP tools.

- The [installer jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52766250250) produced wheels, Debian and RPM packages and a WinGet manifest archive.
- The [container jobs](https://github.com/DattaDhebe/dashdom/actions/runs/52766250084) tested Linux x64 and ARM64 and published a shared image tag.
- The [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52766250268) exercised Homebrew, Scoop and both Linux image architectures.

Two local Windows x64 environments started with v2.0.0 and upgraded
to v2.0.1 offline using the npm archive and the Python wheel. Both
reported the expected versions. Both installed the exact executable
from the native ZIP.
The Windows SDK upgrade check then loaded the installed Python and
Node clients and exercised them against local fixtures.

### Verify a local copy

Use Python 3.11 or later from a checkout with the v2.0.1 tag. Save the
[GitHub release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v2.0.1)
as `release.json` and the [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/2.0.1)
as `registry.json` alongside a `downloads` directory containing all assets.
Run the [offline checker](../../../scripts/check_release.py) from the repository root.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v2.0.1/hosted.json registry.json --check docs/results/v2.0.1/packages.json
```

The checker compares the local Git tag with the measured commit, verifies
every download against the GitHub metadata and checksum files, and checks
the packaged executables against the CI measurements. It reads archives
without running any of their contents. These are consistency checks.
Verify the signing workflow and source revision in a separate step.

### Build provenance

The tag workflow signed the 15 primary downloads, including the
CycloneDX inventory. The [installer](https://github.com/DattaDhebe/dashdom/actions/runs/52766250250) and
[image export](https://github.com/DattaDhebe/dashdom/actions/runs/52766250084) workflows used
[5596e65](https://github.com/DattaDhebe/dashdom/commit/5596e65d742e46dd34503dafe15da7a39a4ecf27) on main
to sign 11 installer files and four image files. Each job verified its
files against the signature bundle before upload. The image signatures
cover the downloadable tar files and checksum files. They do not
cover the separate OCI registry references.

The [source revisions](provenance.json) and [file digests](packages.json)
let you [check the 30 public downloads](../../DEVELOPMENT.md#check-the-published-downloads).
Compare the [candidate and release builds](../rebuilds/v2.0.1/) separately.

## Hosted process measurements

![Launch times, idle memory and executable sizes for all six runners](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309884351) | 2.90 | 9.74 | 11.87 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309884248) | 3.82 | 8.34 | 10.76 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309883992) | 14.64 | 4.24 | 11.52 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309884197) | 7.46 | 6.37 | 11.32 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309884450) | 10.49 | 8.03 | 12.11 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309883651) | 9.30 | 9.34 | 10.91 |

\* Windows ARM64 is tested in CI only. The Windows download targets x64.

The [30 samples](hosted.json) cover launch through MCP initialization and
tool discovery. Median startup ranged from **2.90 to 14.64 ms**.
All six runners met the targets for startup, idle memory and executable size.
The thresholds are 20 ms for startup, 20 MB at idle and 15 MB on disk.
Idle samples were taken after 200 ms with no page open. They measure
RSS on Linux and macOS and working set on Windows. MB is decimal.
Shared runner load varies.

Run `python -B scripts/render_hosted.py docs/results/v2.0.1 --check`
to compare the chart and table with the samples.

## Windows ZIP comparison

The [Windows replay](../release-windows/#v201) uses the executable
extracted from this release and the five reference browsers. It records
the median and P95 for 20 local tasks per warm round, private memory
samples and ten overlapping sessions. The shared host ran background
endurance probes. The loopback server logged two connection resets after
each half of the timing run. The raw records replayed successfully with
1,600 correct answers per browser. The earlier [v2.0.0 study](../release-windows/#v200)
remains available. Neither measures dedicated hardware or public network
performance. The seven-day stability check and 95% success on 2,000
website workflows remain unverified.
