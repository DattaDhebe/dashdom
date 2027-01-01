# Angular and Lit in DashDOM

[a054d0f](https://github.com/DattaDhebe/dashdom/commit/a054d0fd9181b1e427cb9e8003d7e441b7548b18)
passed all five local workflows. [6b82827](https://github.com/DattaDhebe/dashdom/commit/6b82827bc0b579592fddc7a38a91697c7d395d68)
passed one. Both Windows x64 GNU builds report the package version
2.1.1. The source commits and executable hashes identify the two builds.

[![DashDOM went from one of five to five of five local workflows. Chrome 159 passed all five.](../../../assets/framework-clients.svg)](#reproduce)

## Angular 21.2.25

The [timetable app](../../../tests/spa/angular-http/) starts with a choice
of train. The agent clicks **Take G24** and **View timetable** by role
and name. The app updates the URL, imports the timetable module and
reads a JSON response. The answer must be **Platform 4 at 11:34**.
The [harness](../../../scripts/check_angular_http.py) checks the URL and
text at each step and accounts for all five GET requests. Both
`HttpClient` variants also check the response status and content type.

| HTTP client | [6b82827](angular-before.json) | [a054d0f](angular-after.json) | Chrome 159 |
| --- | --- | --- | --- |
| Plain fetch | Exact | Exact | Exact |
| Angular `HttpClient` using XHR | Timed out | Exact | Exact |
| Angular `HttpClient` using `withFetch()` | Wrong text | Exact | Exact |

The [response metadata change](../../ARCHITECTURE.md#response-metadata)
lets scripts read seven selected response headers. It applies the same
limit to same-origin requests. Cookies and arbitrary response fields
remain unavailable through these getters.

## Lit HTML 3.3.3

The [two pages](../../../scripts/check_lit.py) use the published
`lit-html` JavaScript module. Both start with **Wait** when scripts
are off. Each check requires three requests across the static and
scripted visits. The click test must update the existing nodes, keeping
the original button, output and event target.

| Workflow | [6b82827](lit-before.json) | [a054d0f](lit-after.json) | Chrome 159 |
| --- | --- | --- | --- |
| Render a template | Failed on load | G24 on platform 3 | G24 on platform 3 |
| Click **Add seat** | Failed before click | G24 seats: 2 | G24 seats: 2 |

The runtime can now [walk template nodes and read attribute names](../../SPEC.md#walking-the-dom-and-building-selectors).
The DOM preserves attribute order when a value changes and allows
the framework to remove marker attributes created by the HTML parser.

These local pages exercise specific framework operations. They add no
passes to the [100-site study](../web-reads/#development-build-6b82827).
The [modal dialog tests](../../../tests/mcp_stdio/dialog.rs) run separately.

## Browser comparison

The [additional browser runs](references.json) used the same compiled
Angular assets and Lit pages as the DashDOM and Chrome checks. The
[reference runner](../../../scripts/check_framework_references.py)
verified every expected request count, URL and text change. Repeating
the three additional browser runs produced identical reports.

| Browser or engine | Angular | Lit | Total |
| --- | ---: | ---: | ---: |
| DashDOM 6b82827 | 1/3 | 0/2 | 1/5 |
| DashDOM a054d0f | 3/3 | 2/2 | 5/5 |
| Chrome 159.0.8154.112 | 3/3 | 2/2 | 5/5 |
| Edge 159.0.4402.78 | 3/3 | 2/2 | 5/5 |
| Firefox 162.0.1 | 3/3 | 2/2 | 5/5 |
| WebKit 27.2 | 3/3 | 2/2 | 5/5 |

Playwright supplied Firefox and WebKit. The supplemental records
identify those engines and installed Edge by their reported versions.
These five tasks measure correctness only.

## Regression checks

- The [public MCP replay](mcp.json) passed 32 Markdown and 32 CSS
  reads. It used [the original eight URLs](../mcp-reads/cases.json),
  four attempts per mode and the v2.1.1 desktop link.
- The [v1.0.0 contract replay](legacy.json) passed 22 tool schemas and
  11 loopback requests. Both [Playwright 1.66.1 clients](playwright.json)
  passed 116 of 117 operations. The [attribute policy](../../../integrations/cdp/matrix/INPUT-STATE.md)
  still withholds `data-code` from `read.all`.
- The Windows worker passed 987/987 pinned URL cases and both the
  mount and hydration tests for React and Vue. Of 82 isolation and
  policy checks, 75 passed and seven were skipped on Windows.
- [Source CI](https://github.com/DattaDhebe/dashdom/actions/runs/53097294018)
  covers the six target platforms and the distribution bundle.
- The [500-tab trial](script-500.json) verified all 500 scripted tabs
  across 20 processes in one round. It completed 3,000 tool calls and
  1,500 requests. The highest combined working set was 905.2 MiB at
  revisit, below the 1,024 MiB limit. Summing the working sets can count
  shared memory more than once. All 20 workers exited cleanly.

## Timing and private memory

The [timing run](paired.json) alternated the same Windows workers on
a local server. Each completed 80 measured rounds of the standard 20
tasks. The measurements exclude startup and the framework tests above.
Separate trials sampled private memory at 1,600 task boundaries per build.

| Build | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| 6b82827 | 263.52 ms | 451.76 ms | 9.36 MiB |
| a054d0f | 261.04 ms | 459.27 ms | 9.72 MiB |

The similar overall medians hide differences between paired rounds.
In the first 40 pairs, the median ratio of new to previous elapsed time
was 1.082 (95% bootstrap interval 1.012–1.127). The second 40 pairs
gave 1.024 (0.963–1.111). The new build took longer in the first
schedule. The second was inconclusive. Peak sampled private memory
rose by 0.36 MiB. Sampling can miss brief peaks.

The [raw observations](paired.jsonl.gz) came from a shared Windows host
with a separate endurance check once per minute. Compare builds only
within this run. The Windows release packages use MSVC.

## Reproduce

Run the following checks from the repository root with Python 3.11 or
newer. They verify the stored reports, including the fixture digests,
the Chrome reference and the executable hashes used in the timing run.

```sh
python -B scripts/check_angular_http.py --verify docs/results/framework-clients/angular-before.json docs/results/framework-clients/angular-after.json
python -B scripts/check_lit.py --verify docs/results/framework-clients/lit-before.json docs/results/framework-clients/lit-after.json
python -B scripts/check_framework_references.py --verify docs/results/framework-clients/references.json
python -B scripts/test_framework_references.py
python -B scripts/render_framework_clients.py --check
python -B benchmarks/compat/scale.py --sha256 44cc0b8ebac33a8f8af62e1248502999e87ae85b6e93ebbab1ff9fb5c1013d2b --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/framework-clients/script-500.json
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B integrations/cdp/matrix/results.py docs/results/framework-clients/playwright.json --require-target
```

For a fresh run, build each revision separately. Use the same test
harness from this directory's revision for both executables. Set
`DASHDOM` to the executable path. Use the [SPA build prerequisites](../../../tests/spa/)
and a directory containing the original npm archive
[`lit-html-3.3.3.tgz`](https://registry.npmjs.org/lit-html/-/lit-html-3.3.3.tgz).
The Lit harness checks both the archive and the runtime hashes.

```sh
python -B scripts/check_spa_builds.py "$DASHDOM" --build
python -B scripts/check_angular_http.py "$DASHDOM" --output angular.json
python -B scripts/check_lit.py "$DASHDOM" "$ARCHIVES" --output lit.json
```

Add `--chrome PATH` to either framework check with Python Playwright
installed to run a reference browser. Use new output files per build.
The older worker returns a nonzero exit status for both checks and
still saves the observations.

To repeat the additional controls, install Edge and Python Playwright
with its Firefox and WebKit browsers. After building the SPA fixtures,
use the same archive directory. The runner checks the compiled assets
against the stored comparison.

```sh
python -B scripts/check_framework_references.py --archives "$ARCHIVES" --output references.json
```
