# Windows source build checks, 28 December 2026

These were development builds on Windows x86-64 GNU. Both identify
themselves as 0.6.0. The distributed v0.6.0 executable predates these changes.

## Follow-up checks

The [second static collection](static-replay-2.json) used the release build
from the first local fixture run, the corrected reference adapter and a
collector that understands wildcard robots rules. All 100 sources were
attempted. The collector obtained 73 documents. The remaining 27 had
transport, robots, redirect or response errors. All four engines agreed
on all 73 outcomes. Each found the expected text on 62 (84.9%), found
different text on ten and lacked a matching element on one. This includes
a common mismatch for the NASA link. The checks measure static text
extraction only. A shared mismatch warrants reviewing the page and the
expectation before diagnosing an engine problem.

The [first URL run](urls-before.json) exercised all 987 constructor vectors
from the [pinned Web Platform Tests data](../../../benchmarks/compat/#url-constructor-tests).
DashDOM passed 928. The report records Chrome, Edge and Firefox on the
same machine. These are URL parsing results, not browser speed rankings.

The [updated engine](urls.json) passed 933 of 987 with zero skips and no
new failures. Five improvements involved a space before the query or
fragment of an opaque URL. See the [URL Standard](https://url.spec.whatwg.org/#opaque-path-state).
Of the remaining 54 failures, 36 involve a file URL or file base. The
constructor parses addresses in memory. Navigation remains HTTP(S) only.

The [new release build samples](health-2.json) measured 29.26 ms median
startup, 8.35 MB idle and 13.70 MB on disk. This local run missed the
20 ms startup goal. The samples are separate from the previous build
below. Hosted CI records the same metrics for each native runner.

To check variability, [two further blocks](startup-followup.json) compared
both builds, each with three groups of five launches per build. The first
block ran the previous and current builds in order A B B A A B. The next
block reversed that order. The median of the 15 previous and 15 current
launches was respectively 118.15 and 283.86 ms in the first block, then
16.15 and 15.39 ms in the second. Both blocks are retained. This host
did not give a stable speed comparison. The 20 ms goal was not met
consistently here.

## Release build on local fixtures

[All seven cases](offline.json) passed in DashDOM, Chrome for Testing,
Edge and Firefox. Five cases use static HTML. Two require JavaScript.
The [runner](../../../benchmarks/compat/) records the engine versions
and the content hash of every fixture. Lightpanda was not tested.

The [five process samples](health.json) use this same release build.
The executable had already been run on this machine. Every sample
launches a fresh process with no page loaded.

| Measurement | Result | Target |
| --- | ---: | ---: |
| Median launch through MCP initialization and tool discovery | 18.75 ms | < 20 ms |
| Median working set 200 ms later | 8.34 MB | < 20 MB |
| Executable on disk | 13.53 MB | < 15 MB |

MB is decimal. Startup excludes page navigation. These measurements
describe this machine and build only. See [how to reproduce](../../DEVELOPMENT.md#measure-the-engine).

## Earlier public static replay

The [initial collection](static-replay.json) attempted 100 public sources.
The collector skipped 54, including 31 with unsupported robots patterns.
It replayed the remaining 46 documents locally with page scripts disabled.
DashDOM matched the expected text on 40. Each reference browser matched
41. All four missed the same five expectations, including one selector
with no match. Review those expectations before reusing the corpus.

The only disagreement concerned a link containing “Missions” on
`www.nasa.gov`. The reference adapter originally used `textContent`,
which includes hidden navigation. DashDOM skips hidden ancestors.
A follow-up found the label in hidden links, but the document hash had
changed. The cause of the original mismatch remains unconfirmed.

The local run above uses a corrected adapter and a regression case
with hidden text between visible spans. The initial scores are preserved
here separately from the follow-up collection.

This earlier run used a debug executable with SHA-256
`a6105d45a802efbdc99935ba0a0601611a0fb58f447d3e330f13afdab9237a03`.
Replay timings include a new DashDOM process or a new context in
an existing desktop browser. They cannot establish a speed ratio or
measure general website compatibility.
