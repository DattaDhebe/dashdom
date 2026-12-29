# DashDOM v0.9.0 verification

[Release CI](https://github.com/DattaDhebe/dashdom/actions/runs/52518238506) measured five launches of the optimized executable on each shared GitHub runner. The five published executable digests match the corresponding measurements. Windows ARM64 was tested in CI only.

| Runner and log | Startup median (ms) | Idle median (MB) | Executable (MB) |
| --- | ---: | ---: | ---: |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52518238506/job/162480803414) | 3.69 | 8.81 | 10.59 |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52518238506/job/162480803134) | 3.39 | 7.42 | 9.64 |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52518238506/job/162480803493) | 13.63 | 3.90 | 10.14 |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52518238506/job/162480803527) | 6.59 | 5.90 | 9.97 |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52518238506/job/162480803564) | 11.00 | 7.72 | 10.64 |
| [Windows ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52518238506/job/162480802896) (CI only) | 10.64 | 9.16 | 9.58 |

Startup includes process creation, MCP initialization and tool listing. Idle memory is the resident set or working set after 200 ms with no page loaded. Sizes use decimal MB. [All 30 samples](hosted.json) include hashes and thresholds. These measurements describe hosted runs and do not establish speed relative to other browsers.

## Public static extraction

On 29 December 2026 the [first-attempt run](first.json) tried all 100
hosts in the [compatibility plan](../../../benchmarks/compat/). No results
were reused. Each browser received the same HTML with JavaScript disabled.
Collection rules, transport errors and HTTP responses left 24 sources
unavailable. They count toward the denominator and receive no credit.

| Browser | Original expectations | Previously reviewed expectations |
| --- | ---: | ---: |
| DashDOM 0.9.0 | 65/100 | 75/100 |
| Chrome for Testing 159.0.8154.112 | 65/100 | 75/100 |
| Edge 159.0.4402.78 | 65/100 | 75/100 |
| Playwright Firefox 162.0.1 | 65/100 | 75/100 |

All four engines missed the same 11 original expectations. The
[reviewed expectations](../site-audit/) left one shared mismatch on
`www.nasa.gov`. Ordered text agreed on 74 of 76 available documents,
with differences on Open Library and the WTO. The timing boundaries
differ across browsers. This run cannot establish a speedup or broad
JavaScript workflow coverage.

Reproduce the scoring with
`python -B benchmarks/compat/score.py docs/results/v0.9.0/first.json`.
The local Windows x64 GNU executable had SHA-256
`cc37facb6522e8c6affa559c1ec1b09ad320c651d3c9cc525fc61e054e392913`.
The Windows download uses MSVC and has its own digest.

## Agent replies

The same local build returned 320 matching extractions per mode in
[the workflow comparison](../../../scripts/check_workflow_replies.py).
One-call workflows used 320 calls and 226,144 reply bytes. Compact
navigation plus extraction used 640 calls and 295,278 bytes. That
reduced the reply bytes by 23.4% on this workload.
