# What an agent needs from DashDOM after v1

Research reviewed on 28 December 2026 against [`88cc799`](https://github.com/DattaDhebe/dashdom/commit/88cc799a7edb757e822ae6a9b56f23383bc91d03).
The [next goal](../CODEX_GOAL.md) is to let an agent choose the right
control across languages and changing pages, then get just the data it needs.

## Two failures a user can see

I ran the [packaged Windows x64 MSVC build](results/ci-56380eb/Windows-X64/raw.jsonl)
through the independent [stdio client](../benchmarks/mcp_client.py) against
two loopback pages. Both navigations succeeded. Here is the first form.

```html
<form lang="ja">
  <label for="v7">都市</label><input id="v7" name="q">
  <span id="op">Find</span><span id="scope">trains</span>
  <button aria-labelledby="op scope">Go</button>
</form>
```

The page text contained all four strings. The input's snapshot name was
`q`. The button had the text `Go` and no name. To fill “都市” and press
“Find trains”, the agent had to infer associations from neighboring text.
The second page contained a select with 22 options, 99 ordinary buttons
and a final “Finish” button. The snapshot returned 100 references and
20 options. It gave no indication that “Finish” was missing.

The [v1 snapshot code](https://github.com/DattaDhebe/dashdom/blob/88cc799a7edb757e822ae6a9b56f23383bc91d03/src/document.rs)
uses `aria-label`, then the field key or ID. Keep that field compatible.
Expose computed names separately, keep references tied to individual
nodes and let clients page through the matching controls at a known revision.

## Where the bytes go

I rechecked the [packaged Linux log](results/linux-whpx/packaged/raw.jsonl)
and its [report](results/linux-whpx/packaged/report.json) with the v1
[oracle](../benchmarks/report.py). Both browsers answered all 1,600
measured tasks correctly. DashDOM's median elapsed-time ratios were
0.3597 and 0.3965 on that VM. Here is the other side of the same runs.

| Task group | Tasks per browser | DashDOM calls | DashDOM reply bytes | Lightpanda 1.0.11 reply bytes |
| --- | ---: | ---: | ---: | ---: |
| Documents | 320 | 320 | 524,519 | 238,812 |
| Extraction | 320 | 640 | 1,490,619 | 110,137 |
| Dynamic JS | 320 | 560 | 214,998 | 40,290 |
| Forms | 320 | 1,360 | 1,160,107 | 43,233 |
| Navigation | 320 | 720 | 409,403 | 40,929 |
| **Total** | **1,600** | **3,600** | **3,799,646** | **473,401** |

To reproduce, select `kind == "sample"` and `block > 0` from the JSONL.
Group by `engine` and the [task mapping](../benchmarks/workload.py). Sum
`len(calls)` and `response_bytes`. This excludes startup, tool discovery,
warmup and parallel samples. The client counts whole stdout lines,
including JSON-RPC envelopes and any notifications it reads during a task.

Extraction and forms contribute **69.8%** of DashDOM's reply bytes.
The original [drivers](../benchmarks/mcp_client.py) use separate typed
actions with snapshots on DashDOM and one scripted call per task on
Lightpanda. That explains why the **8.03×** aggregate difference cannot
be interpreted as a model token count, cost estimate or inherent engine
overhead. Request bytes were not captured in this comparison.

**Decision.** Try cutting DashDOM's own total by half while keeping every
answer and action. A client extracting prices needs the matching strings.
A client filling the same form several times needs a receipt or updated
references. Count every follow-up. The 50% figure is a proposed product
target, chosen because two groups dominate the data. Preserve a full view.

## What other browsers and specifications suggest

| Evidence | Decision for DashDOM |
| --- | --- |
| [Lightpanda's browser tools](https://lightpanda.io/docs/reference/browser-tools) expose a semantic tree, names, roles and node IDs. [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp/blob/main/docs/tool-reference.md#take_snapshot) exposes identifiers in a textual accessibility snapshot. | Offer a bounded list of actionable native controls and exact filters. Preserve stable IDs for actions on a particular node. |
| [Playwright locators](https://playwright.dev/docs/locators) resolve again after a re-render. Its [actionability checks](https://playwright.dev/docs/actionability) also use geometry and hit testing. | A fresh role/name request may find a replacement. An old reference must fail. Report DOM state only. DashDOM cannot determine pixel visibility, animation or occlusion. |
| [HTML labels](https://html.spec.whatwg.org/multipage/forms.html#the-label-element) associate captions with controls. [Accessible Name 1.1](https://www.w3.org/TR/accname-1.1/) defines name computation. [HTML-AAM](https://www.w3.org/TR/html-aam-1.0/) is a working draft. | Test native and wrapping labels, multiple referenced IDs in order, collisions and mutation. Describe the implemented subset and avoid full accessibility claims. |
| [HTML language preferences](https://html.spec.whatwg.org/multipage/system-state.html#language-preferences) and [W3C directionality guidance](https://www.w3.org/International/questions/qa-html-dir) distinguish client preferences, document language and writing direction. | Check the HTTP header and navigator independently from inherited control language and direction. Preserve logical Unicode order through a real submission. |
| [MCP structured results](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#structured-content) recommend a text representation for compatibility. | Project the data before serialization, keep both representations consistent and retain actionable errors. |
| [WebArena](https://arxiv.org/abs/2307.13854) evaluates task outcomes on functional websites. | Judge the destination, submitted data, number of requests and rejected actions with an independent client. Generated journeys test the browser, not an LLM's reasoning. |

## How far the result generalizes

Six locales cover Latin, Devanagari, Arabic, Japanese and Chinese text,
right-to-left direction and mixed scripts. They are a regression sample.
Real pages can depend on CSS, frames, module graphs, keyboard events or
history routing that these tasks do not exercise. Keep these gaps visible
in the [compatibility guide](SPEC.md).

For broader conformance work, pin an upstream revision of
[Web Platform Tests](https://web-platform-tests.org/running-tests/from-local-system.html)
and a Chromium reference build. Freeze eligible single-origin Window
tests for DOM mutation, labels, forms, events and URL handling before
running either browser. Retain each [variant](https://web-platform-tests.org/writing-tests/testharness.html#variants)
and report [test and subtest](https://web-platform-tests.org/writing-tests/testharness-api.html)
counts, including timeouts, errors and skips. Keep adaptations in a separate
suite. That broader study is a follow-up. No upstream pass rate is claimed here.
