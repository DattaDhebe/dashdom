# DashDOM v2.1.1 verification

The [Windows x64 release](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1)
passed **64 of 64 MCP reads** on 31 December 2026. The
[comparison by page](https://dattadhebe.github.io/dashdom/results/mcp-reads/)
shows where v2.1.0 missed 12 checks. Reading authors inserted by
`document.write()` recovered eight checks. Preserving the live train
result in Markdown recovered four.

| Start (UTC) | Expected desktop bundle | Markdown | First CSS match | Total |
| --- | --- | ---: | ---: | ---: |
| [16:08](../mcp-reads/v2.1.1.json) | v2.1.0, original answers | 32/32 | 32/32 | 64/64 |
| [16:12](../mcp-reads/v2.1.1-updated.json) | v2.1.1, updated setup page | 32/32 | 32/32 | 64/64 |

Each run used the same executable, eight live URLs, two read modes and
four rounds without retries. Only the expected bundle version changed
after the setup page updated. The [runner](../../../benchmarks/compat/#public-mcp-read-checks)
checks text against the [expected answers](../mcp-reads/cases.json).
Five URLs belong to DashDOM documentation. The [100-site study](../web-reads/)
remains separate. These results cannot establish overall website compatibility.

## Packages and upgrades

The [release workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52994550721)
built the tag at [48b2e65](https://github.com/DattaDhebe/dashdom/commit/48b2e6520eba4cff2086258fd8ef36a97d53e4e4).
The [package record](packages.json) lists all 30 verified downloads.
All five packaged executable hashes matched the corresponding hosted builds,
Python wheels, npm archive and MCP bundle. The registry digest matched the bundle.

The [source record](provenance.json) identifies the tag build and the
[main revision](https://github.com/DattaDhebe/dashdom/commit/bf906b2bc76c45c22b50b56dfeb7d425211850e2)
used by the [installer](https://github.com/DattaDhebe/dashdom/actions/runs/52997141453)
and [container](https://github.com/DattaDhebe/dashdom/actions/runs/52997141427)
workflows. See the [public installation checks](https://github.com/DattaDhebe/dashdom/actions/runs/52997141436)
and [attestation instructions](../../DEVELOPMENT.md#check-the-published-downloads).

The Windows ZIP passed the [1.x contract](../../../scripts/check_v1_contract.py)
with 22 MCP tools. It also passed all 987 URL cases. After [upgrading from v2.1.0](../../MIGRATION.md#upgrade-to-211)
on Windows x64, the Python and Node clients passed both MCP access modes.
Both installed workers matched the ZIP executable byte for byte.

To repeat the offline digest check, use a checkout with the v2.1.1 tag.
Put all assets in `downloads` and save the [release metadata](https://api.github.com/repos/DattaDhebe/dashdom/releases/tags/v2.1.1)
and [MCP Registry response](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/2.1.1)
as `release.json` and `registry.json`.

```sh
python -B scripts/check_release.py downloads release.json docs/results/v2.1.1/hosted.json registry.json --check docs/results/v2.1.1/packages.json
```

## Hosted process measurements

![Startup, idle memory and binary size on six shared GitHub runners](hosted.svg)

| Runner | Startup (ms) | Idle (MB) | Binary (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52994550721/job/164085283576) | 3.91 | 9.67 | 11.91 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52994550721/job/164085283408) | 3.82 | 8.41 | 10.82 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52994550721/job/164085283735) | 13.28 | 4.19 | 11.55 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52994550721/job/164085283584) | 8.52 | 6.31 | 11.36 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52994550721/job/164085283794) | 10.34 | 8.07 | 12.15 |
| [Windows ARM64*](https://github.com/DattaDhebe/dashdom/actions/runs/52994550721/job/164085283049) | 12.93 | 9.48 | 10.94 |

\* Windows ARM64 is tested only in CI. The Windows download targets x64.

Each row reports the median startup and idle memory across five launches.
The [30 samples](hosted.json) measure startup through MCP initialization
and tool discovery. Idle memory was sampled after 200 ms without an open page.
Linux and macOS report RSS. Windows reports working set. MB is decimal.
Shared runner load varies. Run
`python -B scripts/render_hosted.py docs/results/v2.1.1 --check` to verify the chart and table.

## Windows ZIP comparison

In the [six-browser replay](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.1),
DashDOM took **68.9 ms** at the median and **82.4 ms** at the 95th percentile
for 20 local tasks with the process already running. All six engines produced
1,600 correct results each. The local timing server logged four connection
resets while reading requests. We retained all 80 measured rounds.
The [timings](../release-windows/v2.1.1/timing/report.json) use MCP for
DashDOM and Playwright for the five reference browsers. They exclude startup.

The [separate memory run](../release-windows/v2.1.1/memory/report.json)
sampled up to 7.6 MiB of private memory for DashDOM and 763.2 MiB for Chrome
including child processes. Brief peaks can fall between samples.
The [session check](../release-windows/v2.1.1/sessions-windows.json) verified
all 30 requests across ten overlapping sessions in one process.

The [Playwright check](../release-windows/v2.1.1/playwright.json)
passed 116 of 117 operations in both Python and Node.js. The remaining
`read.all` case requests a protected attribute. The [matrix](../playwright/)
covers a fixed set of non-rendering operations. Full Playwright compatibility,
comprehensive sandboxing and independent review remain open.

### Variation between the two schedules

Each schedule contributed 40 rounds. Local package verification overlapped
part of the timing run. Machine load varied. Cross-release differences
cannot isolate the effect of the code changes. Ratios in the
[Windows comparison](../release-windows/#v211) use unrounded combined medians.

| Browser | Seed 375923 median (ms) | Seed 887419 median (ms) | Combined median (ms) | Combined P95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| DashDOM | 69.8 | 67.6 | 68.9 | 82.4 |
| Chrome for Testing | 581.6 | 571.2 | 577.1 | 668.6 |
| Microsoft Edge | 754.7 | 746.6 | 749.5 | 849.2 |
| Brave | 711.2 | 695.0 | 702.4 | 787.2 |
| Firefox (Playwright) | 852.6 | 836.5 | 844.8 | 1017.4 |
| WebKit (Playwright) | 461.3 | 450.0 | 457.0 | 553.7 |
