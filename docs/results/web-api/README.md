# Local web API comparison

The original engine matched **0 of 16** expected answers. The updated
engine matched **16 of 16**. Chrome for Testing 159.0.8154.112, Edge
159.0.4402.78 and Playwright Firefox 162.0.1 matched all 16 in both runs.

| Local workflow | [Before](before.json) | [After](after.json) |
| --- | ---: | ---: |
| MutationObserver delivery and records | 0/8 | 8/8 |
| Response construction, reading and cloning | 0/8 | 8/8 |

Each case loads the same local bytes once with scripts disabled and
once with scripts enabled. The output must be absent without scripts.
The second load must produce exactly one matching observation with no
extra requests. See the [fixture guide](../../../benchmarks/compat/WEB_API.md)
for the complete assertions and commands.

Both runs used Windows GNU development builds. The original binary was
the [optimized 5c0e7ed build](../engine-5c0e7ed/). The new binary was a
debug build of `c1d2bdaf364e99d05aaa716275ebd3f67a8b0746`. Both still report
1.4.0. Use the SHA-256 in each report to distinguish them. These tests
compare behavior only. Build modes and CPU load differ.

The cases cover a selected API subset. No public sites were contacted.
These results give zero credit toward the 300-workflow public study.
Streams, binary response readers, transient observation of removed
subtrees and exact record ordering for some grouped moves remain open.

Verify the two reports offline with Python 3.11 or later from the root.

    python -B benchmarks/compat/web_api.py --compare docs/results/web-api/before.json docs/results/web-api/after.json

## Module resolution

The [module comparison](../../../benchmarks/compat/IMPORT_META.md)
runs separately from the 16 cases above. It checks 11 values on a single
page, including import maps, detached calls, nested scopes, a redirect,
query strings and fragments. On the [earlier debug build](module-before.json),
the module loaded but the page could not produce the expected values.
On [ee2a927](module-after.json), DashDOM matched the expected values
alongside the same Chrome, Edge and Firefox builds.

The server counted one GET for the script-off control. With JavaScript
enabled, each engine made three GETs for the page, module entry and
redirect target. None of the resolved assets were requested.
The reports include request traces and failed checks. They omit raw
URLs containing the temporary loopback port.

The two Windows GNU debug binaries identify the engine sources
`c1d2bdaf364e99d05aaa716275ebd3f67a8b0746` and
`ee2a927f8a6d2d2ae67b2b1edc15e398bc952d7d`.

## Custom elements

The [eight lifecycle cases](components.json) ran on the Windows GNU debug
build from `f5cd8a4` and the same reference browsers. DashDOM and Firefox
matched all eight expected arrays. Chrome and Edge matched seven.
The four browsers agreed on **7 of 8** cases.

In `component-html`, the page sets `innerHTML` twice, appends another
element and clears the container. The callback log uses `new` for a
constructor, `in` for connection and `out` for disconnection.

| Engines | Callbacks in order |
| --- | --- |
| DashDOM, Firefox | `new in out new in new in out out` |
| Chrome, Edge | `new in new in out new in out out` |

The [fixture](../../../benchmarks/compat/component_cases.py) expects the
first sequence. The saved report retains the two mismatches and the
combined run exits unsuccessfully. Neither sequence changes the public
website count. Run the [comparison](../../../benchmarks/compat/WEB_API.md)
with `--suite components` to reproduce the check.
