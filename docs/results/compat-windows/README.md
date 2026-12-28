# Windows source build checks, 28 December 2026

These were development builds on Windows x86-64 GNU. Both identify
themselves as 0.6.0. The distributed v0.6.0 executable predates these changes.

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
with hidden text between visible spans. The public collection has
not been repeated. Its original scores are preserved here.

This earlier run used a debug executable with SHA-256
`a6105d45a802efbdc99935ba0a0601611a0fb58f447d3e330f13afdab9237a03`.
Replay timings include a new DashDOM process or a new context in
an existing desktop browser. They cannot establish a speed ratio or
measure general website compatibility.
