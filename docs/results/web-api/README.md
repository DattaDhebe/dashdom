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
