# Reading a binary timetable and previewing a ticket

On 1 January 2027, DashDOM went from **1/3 to 3/3** on three local
JavaScript workflows. The new build read a timetable with embedded
zero and non-UTF-8 bytes. It also opened an in-memory ticket after a
click. All four reference browsers returned the same answers.

![The timetable keeps all 20 bytes and decodes only the title. The checksum is AC.](../../../assets/timetable-bytes.svg)

## Browser comparison

| Engine | Text feed | Binary feed | Ticket preview |
| --- | --- | --- | --- |
| [DashDOM a054d0f](https://github.com/DattaDhebe/dashdom/commit/a054d0fd9181b1e427cb9e8003d7e441b7548b18) | Pass | Failed during script | Failed after click |
| [DashDOM 077ed44](https://github.com/DattaDhebe/dashdom/commit/077ed449f8dc86a5de57ed4916ab77fc1f598104) | Pass | Pass | Pass |
| Chrome 159.0.8154.112 | Pass | Pass | Pass |
| Edge 159.0.4402.78 | Pass | Pass | Pass |
| Playwright Firefox 162.0.1 | Pass | Pass | Pass |
| Playwright WebKit 27.2 | Pass | Pass | Pass |

The [earlier run](before.json) and [new run](after.json) used the same
pages, feeds, expected answers and Chrome binary. The new run added
Edge, Firefox and WebKit. Both DashDOM executables were optimized
Windows x64 GNU builds with package version 2.1.1. Use the source
revisions and executable hashes to distinguish them from each other
and from the published Windows ZIP.

## What changed

Each page first shows **Wait** with JavaScript disabled. The
[harness](../../../scripts/check_blob_reads.py) then loads the same page
with JavaScript enabled. It checks the visible answer and the requests
that reached the local server.

- **Text control.** The script reads a UTF-8 feed. Both builds show
  `京都 Express / 16:25 / 7`.
- **Binary timetable.** The same answer must come from a 20-byte
  record. The page compares `arrayBuffer()` with `bytes()` on a
  clone, checks the marker and flags, verifies the checksum and
  decodes just the title. Treating the full record as UTF-8 with
  replacement would change both end bytes and produce 24 bytes
  after re-encoding. Each timetable test requires two page loads
  and one feed request.
- **Ticket preview.** Clicking **Preview ticket** creates a Blob from
  a typed array view and another Blob. The script clears the original
  array, fetches a temporary URL, checks the size and media type and
  revokes the URL. A second fetch must fail. The saved slices still
  show `G24 / 東京 / 14`. Only the two page loads reach the server.

The [object URL implementation](../../SPEC.md#blobs-and-object-urls)
supports document-local GETs with an optional single byte range.
Binary uploads and blob-backed workers, scripts and navigation remain
unsupported. These fixtures contribute **zero** passes to the
[public website study](../../compat-summary.md).

## Regression checks

- The [public MCP replay](mcp.json) passed **64/64** on the
  [same eight URLs](../mcp-reads/cases.json), with four repetitions
  per mode and the v2.1.1 desktop link. All 32 Markdown and all 32
  CSS reads returned their expected answers.
- The [v1.0.0 contract](legacy.json) passed 22 tool schemas and 11
  loopback requests. [Playwright 1.66.1](playwright.json) passed
  116/117 operations in both Python and Node.js. The
  [attribute policy](../../../integrations/cdp/matrix/INPUT-STATE.md)
  still withholds `data-code` from `read.all`.
- The same executable passed 987/987 pinned URL cases, React and Vue
  mount and hydration, and all five [Angular and Lit tasks](../framework-clients/).
  Of 82 isolation and policy checks, 75 passed and seven were skipped
  on Windows.
- The [scripted session test](script-500.json) kept 500 tabs open
  together across 20 processes. All 3,000 tool calls and 1,500 requests
  completed in one round. The largest of seven combined working set
  samples was 910.3 MiB at revisit, below the 1,024 MiB limit. Shared
  pages may count more than once. All workers exited cleanly.

## Timing and private memory

The [paired trial](paired.json) replayed the standard 20 local tasks
in 80 rounds per build. It excludes startup and measures a different
workload from the three checks above. A separate pass sampled private
memory at 1,600 task boundaries per build.

| Build | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| a054d0f | 242.72 ms | 599.01 ms | 9.28 MiB |
| 077ed44 | 242.08 ms | 522.27 ms | 9.24 MiB |

The first 40 pairs gave a median elapsed-time ratio of 0.996
(new divided by previous, 95% bootstrap interval 0.853–1.047).
The second 40 gave 1.066 (0.969–1.238). Both intervals include 1,
so the run establishes no clear change in speed. Short memory peaks
may fall between samples.

The [raw samples](paired.jsonl.gz) came from a shared Windows host
with a separate endurance check every minute. Compare builds only
within this run. The published Windows packages use MSVC.

## Native decoder follow-up

The [Intel macOS job](https://github.com/DattaDhebe/dashdom/actions/runs/53102420737/job/164438149944)
reported a JavaScript execution failure in the large UTF-8 regression
test on the earlier implementation. [Build 2eb7660](https://github.com/DattaDhebe/dashdom/commit/2eb76602ec3fb6e02031d7e1ce9aaf06b12d85ec)
moves whole-body byte decoding into Rust. It keeps the original test,
the 300 ms script turn limit and the 8 MiB input and output limits.

On Windows the new build passed [all three local workflows](decoder.json)
and [64/64 public reads](decoder-mcp.json). The same-day
[Windows v2.1.1 download](../mcp-reads/v2.1.1-2027-01-01.json) also passed
all 64 public reads. The timing and memory results above apply to the
earlier pair of builds.

## Reproduce

From the repository root, use Python 3.11 or later to check the saved
records and regenerate the illustration in memory.

```sh
python -B scripts/test_blob_reads.py
python -B scripts/check_blob_reads.py --verify docs/results/blob-reads/before.json docs/results/blob-reads/decoder.json
python -B scripts/check_blob_reads.py --all-browsers --verify docs/results/blob-reads/before.json docs/results/blob-reads/after.json
python -B scripts/render_timetable_bytes.py --check
python -B benchmarks/compat/scale.py --sha256 0c94ef0a1d73bff100cb3437d9d53d22db8a6c7bc136deb75ffdb57fa55088b8 --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/blob-reads/script-500.json
python -B integrations/cdp/matrix/results.py docs/results/blob-reads/playwright.json --require-target
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
```

For fresh local measurements, build both revisions separately and use
this revision's harness for both executables. Set `PREVIOUS`, `DASHDOM`
and `CHROME` to the respective executable paths. Install Python
Playwright with Firefox and WebKit and have Edge available locally.

```sh
python -B scripts/check_blob_reads.py "$PREVIOUS" --chrome "$CHROME" --output before.json
python -B scripts/check_blob_reads.py "$DASHDOM" --chrome "$CHROME" --all-browsers --output after.json
python -B scripts/check_blob_reads.py --all-browsers --verify before.json after.json
```

Use new output paths each time. Run the first command separately as
the earlier executable saves its failures and exits with a nonzero
status. To check only DashDOM, omit both browser options.
