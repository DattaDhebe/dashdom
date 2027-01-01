# Reading HTML with jQuery

Development build [bbfa588](https://github.com/DattaDhebe/dashdom/commit/bbfa5881ae2c3f6584de22ce5434df531acbf03b)
passed a workflow with the unmodified jQuery 3.7.1 and 4.0.0 distributions.
Both runs on [6a3a799](https://github.com/DattaDhebe/dashdom/commit/6a3a7995e8bfaff38781c79fe3fdd48fcefabaee)
stopped at the scripted step. These Windows x64 GNU builds report the
same version as v2.1.1. The source revisions and executable hashes
identify which code ran.

| Script | [6a3a799](baseline.json) | [bbfa588](candidate.json) | Chrome 159.0.8154.112 |
| --- | --- | --- | --- |
| jQuery 3.7.1 | Failed before click | Passed | Passed |
| jQuery 4.0.0 | Failed before click | Passed | Passed |

## What the workflow requires

The [test page](../../../scripts/check_jquery.py) rearranges a list of
stops, then asks jQuery to merge overlapping selections in document
order. It parses a card containing a link and a button in a separate
document. The card must be disconnected, the link must resolve correctly
and moving the card into the live document must preserve the button's
identity. Clicking that button through a delegated handler must produce
**Harbour to Pier to Park /trips/map**.

With scripts off, the page shows only “Waiting” in the result and has
no button. The scripted run needs “Ready” and a button before the click.
Each successful check requires exactly three local GETs across both
modes. Both reports pin the same page, npm archives and Chrome binary.
The harness uses DashDOM over MCP and Chrome via Playwright. These are
two versions of one local workflow. Neither adds public-site credit.

[HTML parsing and node order](../../SPEC.md#parsing-html-into-a-separate-document)
cover the APIs used here. XML parsing, full document editing and the
rest of the jQuery API have separate requirements.

## Independent ready handlers

A second [loopback test](../../../scripts/check_jquery_ready.py) registers
two ready handlers. In the throwing case the first handler throws a
`TypeError`. jQuery reports that error from a timer. The other handler
changes “Wait” to “Route 24”. Without JavaScript the answer is absent.

| jQuery | [bbfa588 with recovery](ready-before.json) | [Callback fix with recovery](ready-after.json) | Chrome 159 |
| --- | --- | --- | --- |
| 3.7.1 | Script error | Route 24, one exception | Route 24, one exception |
| 4.0.0 | Script error | Route 24, one exception | Route 24, one exception |

Both DashDOM builds stopped on the throwing case in strict mode. With
the throw removed, both returned the answer in both modes. The two
recovered answers count as **partial reads**. Each DashDOM attempt
required three local GETs for robots.txt, the document and jQuery.
Chrome requested the document and, with scripts enabled, the library.
The test uses a 300 ms quiet interval to catch a delayed exception.

The [callback build](https://github.com/DattaDhebe/dashdom/commit/00e2b0de6367e5009040c595ac028ca43925d926)
also passed [all 64 public MCP checks](ready-mcp.json) across eight
URLs. Its [v1.0.0 client replay](ready-legacy.json) and
[Playwright matrix](ready-playwright.json) reproduced the parser build's
outcomes, including the `read.all` limitation.

The jQuery test isolates one way a page can fail after initialization.
It cannot establish which scripts caused errors in the [public study](../web-reads/).

## Callback timing and memory

The [callback comparison](ready-paired.json) used the same Windows GNU
executables as the two ready-handler recordings. The shared machine was
busy during this run. Compare the two builds within this table only.

| Build | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| bbfa588 | 101.70 ms | 176.90 ms | 9.81 MiB |
| 00e2b0d | 101.12 ms | 159.72 ms | 9.81 MiB |

Each build ran 80 measured rounds and a separate 1,600 private-memory
samples. The median paired time ratios were 0.983 and 0.968. The first
95% bootstrap interval included 1 (0.952–1.028). The second was just
below 1 (0.935–0.998). These results do not establish a consistent
speedup. The [raw observations](ready-paired.jsonl.gz) cover the standard
20 tasks. They exclude startup and the jQuery test.

## HTML parser timing and memory

We used the same Windows 11 machine and Rust 1.101.0 release profile in
both builds. Each worker completed 1,600 measured tasks over 80 rounds,
excluding startup. The standard 20 tasks do not include the jQuery page.
Separate runs sampled private memory at 1,600 task boundaries per build.

| Build | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| 6a3a799 | 48.38 ms | 60.27 ms | 8.20 MiB |
| bbfa588 | 48.86 ms | 57.28 ms | 8.59 MiB |

The paired time ratios were 0.989 and 0.999 across two schedules of
40 rounds each. Both 95% bootstrap intervals included 1
(0.972–1.020 and 0.964–1.052). The [paired report](paired.json) and
[recorded observations](paired.jsonl.gz) show no clear change in elapsed
time. Sampling can miss short peaks. A separate local endurance trial
ran once per minute on this shared host. Compare only these two builds
within this test. The published Windows packages use MSVC.

## Other checks on the HTML parser build

- The [eight-URL MCP test](mcp.json) passed all 32 Markdown and 32 CSS
  checks on the original schedule with the v2.1.1 download link.
- The [v1.0.0 client replay](legacy.json) checked 22 tool schemas and
  11 requests. Both [Playwright clients](playwright.json) passed 116
  of 117 operations. The [attribute policy](../../../integrations/cdp/matrix/INPUT-STATE.md)
  still blocks `data-code` in `read.all`.
- The [500-tab trial](script-500.json) completed 3,000 tool calls across
  20 processes with JavaScript enabled. All tabs were checked before
  the first revisit. The highest of seven combined working-set samples
  was 842.9 MiB under a 1,024 MiB budget. Summing working sets can count
  shared memory repeatedly. This single round on loopback measures
  simultaneous state, with no claim about sustained operation.

## Replay

Run the offline checks with Python 3.11 or later from the repository root.

```sh
python -B scripts/test_check_jquery.py
python -B scripts/test_check_jquery_ready.py
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B integrations/cdp/matrix/results.py docs/results/jquery/playwright.json --require-target
python -B benchmarks/compat/scale.py --sha256 1e38aa5743fcd23c70f2f6430578e1eaeb40ca6c86eca0922c7b0eaa15d441a9 --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/jquery/script-500.json
```

To run a new jQuery trial, build DashDOM and download the two pinned npm
archives. The harness checks the archive hashes before loading scripts
and serves only the fixture and library on loopback.

```sh
cargo build --locked --release
mkdir -p target/framework-lab
npm pack --ignore-scripts --pack-destination target/framework-lab jquery@3.7.1 jquery@4.0.0
python -B scripts/check_jquery.py target/release/dashdom target/framework-lab
python -B scripts/check_jquery_ready.py target/release/dashdom target/framework-lab
```

Append `.exe` on Windows. For the Chrome control, install Playwright
1.66.1 for Python and add `--chrome /path/to/chrome` to either command.
