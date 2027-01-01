# Reading the initial counter through a window ID

**Development `6f7a1ef` · Windows 11 x64 · 2 January 2027 IST**

The [pinned example](../pilot/REVIEW.md#three-possible-replacements-from-public-source)
uses the HTML IDs of a button and a span as JavaScript variables. A
microtask reads those variables to set the initial count. DashDOM v2.1.1
could locate the elements through `getElementById`, but the original page
uses bare identifiers. Without those variables the span stayed empty.

The [development lookup](../../../SPEC.md#element-ids-on-the-window) exposes
unique HTML IDs while preserving existing globals. The [regressions](../../../../tests/mcp_stdio/lifecycle.rs)
exercise renames, shadow trees, duplicate IDs, assignment, removal and
unknown variables. The static Reader stays script-free.

| Windows build | Without JavaScript | With JavaScript | Agent decision |
| --- | --- | --- | --- |
| v2.1.1 | Empty | Empty | Absent in both |
| `6f7a1ef` | Empty | 0 | Observed only after scripts |

The [recording](counter.json) uses the unchanged HTML from an existing
source checkout. Each CLI comparison used one document. MCP made separate
reads with identical source digests. No button was clicked. The [original
Linux controls](../pilot-control/#counter-source-separate-first-attempts)
retain one DashDOM miss and two unmatched request sequences. This Windows
follow-up provides no live-study credit.

## Reproduce

Use the [build commands](../../../LAUNCH.md#build-and-replay). Set
`STABLE` and `DEV` to the respective executables. The scripts include
a small self-contained counter. To also test the original source, set
`HTML` to the unchanged `demos/public-class-arrow-functions/index.htm`
from the [pinned checkout](https://github.com/bennadel/JavaScript-Demos/blob/ca90fde71e639a7f7a2112a1b337d48008cd2936/demos/public-class-arrow-functions/index.htm).
The test checks its hash before use. Omit `--counter-source "$HTML"`
to use just the bundled fixtures.

```sh
python -B integrations/dashdom/test_needs_javascript.py --dashdom "$STABLE" --counter-source "$HTML"
python -B integrations/dashdom/test_needs_javascript.py --dashdom "$DEV" --development --counter-source "$HTML"
python -B benchmarks/compat/pilot_examples.py --check docs/results/launch/pilot-control/counter.jsonl
python -B integrations/cdp/matrix/results.py docs/results/launch/window-ids/matrix.json --require-target
python -B integrations/cdp/test_shadow.py --replay
python -B scripts/measure_replies.py --replay docs/results/launch/window-ids/compact
```

## Other checks on the same executable

The Windows GNU worker SHA-256 is
`4df953a7b058b08ab58bceb1006484030af6bc05bcec048dd2a054db3f253897`.
The [local bridge ZIP](../playwright/#package-for-a-clean-consumer)
SHA-256 is `85843dc0b4b8f16334c6fe781916956d0aa11ed44d138bb8118f82d1873eccc2`.

- Formatting, Clippy, 705 Rust tests, two documentation tests, 22 MCP
  schemas and 11 legacy requests passed. Development passed all 16
  workflow tests. Stable passed 15 with one development-only skip.
- Playwright 1.66.1 passed [116/117 original operations](matrix.json)
  and [20/20 additional checks](components.json) in Python and Node.
  The protected attribute remains unavailable.
- [Five agent tests](../../../../integrations/frameworks/SCRIPTED.md)
  passed including Hermes and LangChain. The [agent-browser results](../../../../integrations/frameworks/AGENT_BROWSER.md)
  stayed at seven supported operations out of ten.
- The [paired byte trials](compact/report.json) repeated the
  [20-task procedure](../compact/) against `88cc799`. Both workers
  answered 800/800 correctly in each trial, using 1,800 calls each with
  zero retries, timeouts or failures. Responses fell from 1,899,178 to
  877,420 bytes (53.80%) and from 1,900,468 to 877,484 bytes (53.83%).
  These are message sizes only. [Raw rows](compact/raw.jsonl) and
  [transcript checksums](compact/manifest.json) are included.
