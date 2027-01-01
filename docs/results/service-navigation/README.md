# Reading a GOV.UK service menu

DashDOM passed **four of four** local checks with GOV.UK Frontend 6.6.0,
up from two. The menu component reads a CSS custom property to decide
whether the desktop navigation should be open. The earlier build could
read the breakpoint from an inline declaration. When the same value
came from a style block, the component failed during initialization.

## What the tests showed

| Test | [607fbc0](../runtime-pools/) | [95a9638](https://github.com/DattaDhebe/dashdom/commit/95a96384d54f91d5c1bc388deb7fc0c49e3b8796) | Chrome | Edge | Firefox | WebKit |
| --- | --- | --- | --- | --- | --- | --- |
| Open one accordion section, expand all, collapse all | Pass | Pass | Pass | Pass | Pass | Pass |
| Read the menu with an inline breakpoint | Pass | Pass | Pass | Pass | Pass | Pass |
| Read the menu with one `:root` rule | Failed | Pass | Pass | Pass | Pass | Pass |
| Read the menu with the entire stylesheet embedded | Failed | Pass | Pass | Pass | Pass | Pass |

[Before](before.json) and [after](after.json) record identical page,
asset and answer hashes. We ran both builds on Windows x64 on
1 January 2027. Both development binaries report 2.1.1. The hashes
distinguish them from each other and the [packaged release](../v2.1.1/).
Both comparisons used Chrome 159.0.8154.112, Edge 159.0.4402.78,
Playwright Firefox 162.0.1 and Playwright WebKit 27.2.

The [test](../../../scripts/check_service_navigation.py) serves a pinned
JavaScript bundle and local pages over loopback. Each static control
must read only `Wait`. The accordion checks the hidden state and ARIA
attributes after each click and returns **Collect at Monday 09:30**.
The menu must open in desktop mode with its toggle hidden. It returns
**Collect: /travel/collect** without following the link. DashDOM uses
strict script handling with one allowed script request. Unexpected
requests, initialization errors and wrong answers fail the check.

The [style reader](../../SPEC.md#root-custom-properties) takes literal
values from eligible document styles. It never downloads a stylesheet.
The study exercises one library in controlled pages. It adds zero
points to the [public website study](../web-reads/).

## Other checks on the same executable

[All 64 public MCP reads](mcp.json) passed. That run repeated Markdown
and CSS selector reads four times each on eight URLs, five of which
are DashDOM documentation pages. It uses the published 2.1.1 bundle link.

In a separate [20-task comparison](paired.json), we alternated two
resident builds on a shared Windows x64 machine with a stability trial
running in the background. Each build completed 80 timed rounds across
two schedules. We excluded startup and measured private memory in
separate runs at 1,600 task boundaries per build.

| Build | Median per 20 tasks | P95 | Highest private memory sample |
| --- | ---: | ---: | ---: |
| 607fbc0 | 133.56 ms | 152.86 ms | 8.72 MiB |
| 95a9638 | 133.80 ms | 163.38 ms | 8.93 MiB |

The 95% bootstrap intervals for the paired time ratio (previous divided
by updated) were 1.001–1.065 and 0.962–1.030. Only the first schedule
favored the new build clearly. The combined median barely changed and
both P95 and peak sampled private memory increased. The [recording](paired.jsonl.gz)
covers the general workload. It does not measure menu initialization
speed or total memory under concurrent load.

## Reproduce

With Python 3.11 or newer, check the published reports offline from
the repository root.

```sh
python -B scripts/test_service_navigation.py
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
```

Build each linked source revision with
`cargo build --release --locked --bin dashdom`. Keep the executables
separate. Use an empty directory for the archive and a new path for
each output. The script checks the archive, bundle and stylesheet
hashes before execution. The npm command downloads the archive without
installing the package.

```sh
mkdir govuk
npm pack --ignore-scripts --pack-destination govuk govuk-frontend@6.6.0
python -B scripts/check_service_navigation.py --packages govuk --dashdom "$DASHDOM" --output native.json
```

For all five browsers, use Playwright with a local Chrome executable,
Edge, Firefox and WebKit. A comparison exits nonzero when any case
fails, including the two expected failures on 607fbc0.

```sh
python -B scripts/check_service_navigation.py --packages govuk --dashdom "$DASHDOM" --output comparison.json \
  --browser chrome --chrome "$CHROME" --browser edge --browser firefox --browser webkit
```

On Windows, use the same toolchain and flags for both builds and
install psutil 7.2.2 to record a new paired trial.

```sh
python -B scripts/compare_builds.py --baseline BEFORE.exe --candidate AFTER.exe --out NEW.jsonl.gz
```
