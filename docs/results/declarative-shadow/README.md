# Declarative Shadow DOM in server-rendered pages

[DashDOM c5110e6](https://github.com/DattaDhebe/dashdom/commit/c5110e6573dc404cf12db8bded73ad2b82835c6f)
passed **12 of 12** local cases, up from 2 on [95a9638](../service-navigation/).
A separate Lit component updated its seat count when the MCP client
clicked a button. The earlier build stopped before that click.

![Two controls already passed. All ten remaining cases now pass, including nested roots and component updates.](cases.svg)

## What changed

When an HTML response contains a valid `<template shadowrootmode="open">`,
the browser creates a shadow root before a component's constructor runs.
The component can update existing content without rebuilding it. Closed
roots follow the same lifecycle while staying out of `host.shadowRoot`.
A matching call to `attachShadow` clears and returns the parsed root once.

[The parser](../../../src/document/tree.rs) reuses the fragment created
by html5ever. [Page bindings](../../../src/web.js) create wrappers on
demand. The normal page loader skips scripts inside the root. Ordinary
document queries and MCP actions stay in the light DOM. See the
[scope and limitations](../../SPEC.md#declarative-shadow-dom).

## Browser comparison

We ran two optimized Windows x64 builds on 1 January 2027. Both report
version 2.1.1 and differ from the [v2.1.1 package](../v2.1.1/). The
[before](before.json) and [after](after.json) reports identify each
executable by SHA-256 and share the same ordered fixture digest.

| Engine | Before | After |
| --- | ---: | ---: |
| DashDOM | 2/12 | 12/12 |
| Chrome 159.0.8154.112 | 12/12 | 12/12 |
| Edge 159.0.4402.78 | 12/12 | 12/12 |
| Playwright Firefox 162.0.1 | 12/12 | 12/12 |

Each of the [12 documents](../../../benchmarks/compat/declarative_shadow_cases.py)
runs once with scripts disabled and once with scripts enabled. The
designated result must be absent on the first load and match one exact
array on the second. Each load permits one request. The two unchanged
controls keep invalid parents and declarations inserted with
`innerHTML` inert. These pages earn zero credit toward the
[public workflow study](../web-reads/).

## Lit and an agent click

The [Lit test](../../../scripts/check_lit.py) checks the archive and
runtime hashes of lit-html 3.3.3. The page supplies a reservation
component with a route, an empty summary container and a named slot.
Its button and public output are in the light DOM. The slot receives
the click and the component renders a second time. The test requires
the same summary element after the update.

| Phase | Required output | [95a9638](lit-before.json) | [c5110e6](lit-after.json) | Chrome |
| --- | --- | --- | --- | --- |
| Scripts disabled | Add seat · Wait | Pass | Pass | Pass |
| Component connected | Add seat · G24 seats: 1 | Failed | Pass | Pass |
| Click **Add seat** once | Add seat · G24 seats: 2 | Did not run | Pass | Pass |

Chrome passed in both runs. Each run recorded exactly two document GETs
and one module GET. The harness starts a local server, grants DashDOM
only that origin and closes the worker after the case.

## Timing and memory

The separate [20-task benchmark](paired.json) used two resident workers
on a shared Windows x64 machine with a stability trial running. Each
build completed two schedules of 40 timed rounds. Startup is excluded.
A separate pass sampled private memory at 1,600 task boundaries per build.

| Build | Median per 20 tasks | P95 | Highest private memory sample |
| --- | ---: | ---: | ---: |
| 95a9638 | 59.28 ms | 74.82 ms | 9.02 MiB |
| c5110e6 | 59.56 ms | 72.01 ms | 8.61 MiB |

The two 95% bootstrap intervals for the paired time ratio were
0.933–1.028 and 0.926–1.066. Both include 1. The data show no clear
speed change. The [raw observations](paired.jsonl.gz) cover the general
workload. Machine load varies, so compare builds within a trial.

The [500-tab trial](script-500.json) measured a different quantity.
The highest combined working set sample across 20 processes was
**1,001.0 MiB** against a 1,024 MiB budget. There were seven samples
and all 20 processes exited cleanly. The trial completed 3,000 tool
calls and 1,500 HTTP requests.

## Regression checks

- [64/64 MCP reads](mcp.json) on eight public URLs, with Markdown and
  CSS selector checks repeated four times each.
- [987/987 URL cases](url.json) with zero skips.
- [116/117 Playwright operations](playwright.json) in both Python and
  Node.js. The bridge still protects the fixture's `data-code` attribute.
- [v1.0.0 client checks](legacy.json) passed with 22 tool schemas and 11
  requests to the loopback server.

## Reproduce

Run the saved comparisons offline with Python 3.11+ at the repository root.

```sh
d=docs/results/declarative-shadow
python -B benchmarks/compat/web_api.py --suite declarative --compare "$d/before.json" "$d/after.json"
python -B scripts/check_lit.py --declarative --verify "$d/lit-before.json" "$d/lit-after.json"
python -B scripts/render_shadow.py --check
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B integrations/cdp/matrix/results.py "$d/playwright.json" --require-target
python -B benchmarks/compat/scale.py --javascript --sessions 500 --max-rss-mib 1024 --sha256 ff7ee9ba3d191da9d76bc0bcdc19c1387a56e9be8cdf1f2d57c6c7b865d819a4 --check "$d/script-500.json"
```

Build each linked source revision with `cargo build --release --locked --bin dashdom`.
Use the same toolchain and flags for both and keep the executables
separate. For a fresh browser run, use the updated test scripts, Python
Playwright 1.66.1 with its Firefox build, an installed Edge and a Chrome
executable. Choose new output paths for each build. The earlier build
exits nonzero on both workflows.

```sh
mkdir lit-packages
npm pack --ignore-scripts --pack-destination lit-packages lit-html@3.3.3
python -B benchmarks/compat/web_api.py --suite declarative --dashdom "$DASHDOM" \
  --browser chrome --chrome "$CHROME" --browser edge --browser firefox > cases.json
python -B scripts/check_lit.py "$DASHDOM" lit-packages --declarative --chrome "$CHROME" --output lit.json
```

On Windows with psutil 7.2.2, run the paired benchmark with
`python -B scripts/compare_builds.py --baseline BEFORE.exe --candidate AFTER.exe --out NEW.jsonl.gz`.
