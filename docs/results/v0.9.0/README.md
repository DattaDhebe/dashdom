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
