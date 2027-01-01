# Development checks after the dynamic import fix

**8d0d28e, 1 January 2027.** Windows 11 x64 build 26300, Rust GNU
1.101.0, Python 3.13.11, Node 24.22.3 and Playwright 1.66.1.
The binary still reports 2.1.1. The development executable SHA-256 is
`e843421f86c03cabc8675fe36c70303b247169ab6b81eaf2fb3af6cf19bb14c6`.

In a read-only comparison a page could already contain the expected text,
catch a failed dynamic import and look healthy. The opt-in comparison now
records source denials, missing modules and rejected module evaluation.
The [workflow](../../../../integrations/dashdom/) treats those cases as
inconclusive. The static Reader stays script-free. Ordinary navigation and
the release binary do not acquire the new diagnostics.

| Check | Actual result |
| --- | --- |
| [JavaScript decision tests](../../../../integrations/dashdom/test_needs_javascript.py) | Development 14/14. Stable Windows release 13 passed and one development-only test skipped. |
| Rust | 700 passed across all targets plus two documentation tests. Formatting and Clippy passed. |
| CLI and MCP | 22 tool schemas, full and compact responses and 11 legacy-client requests verified. |
| [Original Playwright matrix](matrix.json) | 116/117 paired. The bridge still withholds the protected attribute. |
| [Extracted bridge ZIP](components.json) | 20/20 additional checks with both clients. |
| [Agent adapters](../../../../integrations/frameworks/SCRIPTED.md) | All five host and reader tests passed. The separate [agent-browser check](../../../../integrations/frameworks/AGENT_BROWSER.md) retained seven working operations and three unsupported ones. |

## Compact response bytes

The [new run](compact/report.json) repeated the [earlier trial](../verification/)
against `88cc799`. Both sides answered 800/800 correctly per trial using
1,800 measured calls. No retries, failures or timeouts.

| Trial | Original bytes | Compact bytes | Reduction |
| --- | ---: | ---: | ---: |
| 1 | 1,899,178 | 877,420 | 53.80% |
| 2 | 1,900,468 | 877,484 | 53.83% |

[Raw observations](compact/raw.jsonl) · [Checksums and conversation files](compact/manifest.json)
· [Exact trial commands](../compact/) · [Consumer installation](../playwright/#package-for-a-clean-consumer)
· [Build and contract checks](../../../LAUNCH.md#build-and-replay)

```sh
python -B scripts/measure_replies.py --replay docs/results/launch/imports/compact
python -B integrations/cdp/matrix/results.py docs/results/launch/imports/matrix.json --require-target
python -B integrations/cdp/test_shadow.py --replay
```
