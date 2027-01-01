# When a callback writes an answer and then throws

**Development build `642782c` · 2 January 2027 IST · Windows 11 x64**
The [Windows GNU executable](../../../LAUNCH.md#build-and-replay) reports
2.1.1 and has SHA-256
`12c02607142412e63c27d27bd00bca6924da068cba25858a94b0576e66ff2804`.
Use that digest to distinguish this build from the stable download.

With [the previous build](../imports/), a mutation observer could write
the requested text and throw. The comparison still said that JavaScript
produced the answer. The same problem affected custom element reactions
and IndexedDB handlers. In this build a failed callback makes the
[read-only comparison](../../../../integrations/dashdom/) inconclusive,
including when the text was already present. The diagnostic counts errors
without storing the thrown value or interrupting later callbacks.

| Check | Result |
| --- | --- |
| [Local script comparisons](../../../../integrations/dashdom/test_needs_javascript.py) | Development passed 15/15. Stable v2.1.1 passed 14 with one development-only skip. |
| Rust, CLI and MCP | Formatting, Clippy, 702 Rust tests and two documentation tests passed. Verified 22 tool schemas and 11 legacy requests. |
| [Locked Playwright matrix](matrix.json) | Both clients passed 116/117 with Playwright 1.66.1. The bridge still withholds the protected attribute. |
| [Extracted ZIP](components.json) | Python and Node passed all 20 additional open shadow root checks. The local ZIP SHA-256 is `2d3c0a9ba56be8c9b958b942db8c8c9f19cd0458ca18f4b17d0330079c5c99b4`. |
| [Agent hosts](../../../../integrations/frameworks/SCRIPTED.md) | Five tests passed, including Hermes and LangChain. [agent-browser](../../../../integrations/frameworks/AGENT_BROWSER.md) supported seven operations. Heading text, selector count and interactive snapshots remain unsupported. |

## Response bytes against the original baseline

Each trial used the [20-task workload](../compact/) and 40 paired blocks.
Each side produced 800 correct answers in 1,800 measured calls per trial.
There were no retries, failures or timeouts. The byte totals match the
[previous build](../imports/). This comparison measures message sizes only.

| Trial | `88cc799` bytes | `642782c` bytes | Reduction |
| --- | ---: | ---: | ---: |
| 1 | 1,899,178 | 877,420 | 53.80% |
| 2 | 1,900,468 | 877,484 | 53.83% |

[Raw observations](compact/raw.jsonl) · [Conversations and checksums](compact/manifest.json)
· [Computed totals](compact/report.json) · [Consumer commands](../playwright/#package-for-a-clean-consumer)

```sh
python -B scripts/measure_replies.py --replay docs/results/launch/callbacks/compact
python -B integrations/cdp/matrix/results.py docs/results/launch/callbacks/matrix.json --require-target
python -B integrations/cdp/test_shadow.py --replay
python -B scripts/evidence_dashboard.py --check
```
