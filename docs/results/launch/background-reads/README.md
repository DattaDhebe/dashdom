# When a page handles a failed background read

**Development `a24e164` · Windows 11 x64 · 2 January 2027 IST**

A value can be present in the initial document and remain unchanged
because a worker never loaded. Two loopback pages started with
`<p id=result>answer</p>`. Each requested a missing resource and
handled the error. Both returned `answer` before and after scripts.

| HTTP 404 fixture | v2.1.1 failed sources | Development failed sources | Agent recommendation |
| --- | ---: | ---: | --- |
| Dedicated worker | 0 | 1 | Static on v2.1.1, inconclusive on development |
| EventSource | 0 | 1 | Static on v2.1.1, inconclusive on development |

The [recording](comparison.json) contains both Windows binary hashes,
document hashes, extracted values and decisions. The same comparison
helper interpreted each build's crawl report. In development, the Rust
engine retains the reason the background task ended until delivery.
This distinguishes an HTTP failure from the normal end of an event
stream. Both can trigger `onerror`. Closing a stream or terminating a
worker before delivery does not add a failure. See the [diagnostic
scope](../../../CRAWLING.md) and [Rust regressions](../../../../src/crawl/module_recovery_tests.rs).

## Reproduce offline

Start with the [build and test environment](../../../LAUNCH.md#build-and-replay).
Use the development executable for `DEV`. The four loopback
comparisons above use the fixtures in
[`HANDLED_CLIENT_FAILURES`](../../../../integrations/dashdom/test_needs_javascript.py).
To inspect each binary directly, serve the paragraph above with the
corresponding inline script. Return 404 for `/missing` and allow the
page in the fixture's robots file. The automated tests start their own
server, scope the browser to that origin and verify the adapter reply.

```sh
cargo test --locked --lib crawl::module_recovery_tests:: -- --test-threads=1
python -B integrations/dashdom/test_needs_javascript.py --dashdom "$DEV" --development
python -B integrations/frameworks/test_scripted.py --dashdom "$DEV" --hermes --langchain --development
python -B integrations/cdp/matrix/results.py docs/results/launch/background-reads/matrix.json --require-target
python -B integrations/cdp/test_shadow.py --replay
python -B scripts/measure_replies.py --replay docs/results/launch/background-reads/compact
```

## Checks on the same executable

The Windows GNU executable SHA-256 is
`caa48bef4c5a19642a4c90036f57ec7fdc4aa4ed94ac5a48a22412ae402fdcaa`.
The [local bridge ZIP](../playwright/#package-for-a-clean-consumer)
SHA-256 is `fc6609b7cf20011b507b3f9de22a6b390dc73c5376f8374bf86b20c79b9ec0ac`.

* Formatting, Clippy, 707 Rust tests, two documentation tests, 22 tool
  schemas and 11 legacy requests passed. All 16 workflow tests and five
  framework checks passed, including Hermes and LangChain.
* The [URL corpus](url.json) passed 987/987 with no skips. Playwright
  1.66.1 passed [116/117 operations](matrix.json) and [20/20 additional
  checks](components.json) across Python and Node. The custom attribute
  restriction and the [three agent-browser gaps](../../../../integrations/frameworks/AGENT_BROWSER.md)
  remain.
* The [20-task procedure](../compact/) compared `88cc799` with
  `a24e164` over two 40-block trials. Each side answered 800/800 correctly
  using 1,800 calls per trial. Reply bytes fell from 1,899,178 to 877,420
  and from 1,900,468 to 877,484. The reductions of 53.80% and 53.83%
  match the [previous build](../window-ids/). These measurements cover
  response sizes only. [Report](compact/report.json) · [Raw observations](compact/raw.jsonl) · [Checksums](compact/manifest.json).
