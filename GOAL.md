# DashDOM goal

A fast, lightweight browser engine for automation, crawling and AI agents. JavaScript execution, no graphical rendering.

Keep a single Rust engine behind the JSON CLI, Rust API and local MCP
server. Automation tools should be able to interact with the live DOM.
Crawlers should be able to extract links and content from static HTML
and pages updated by JavaScript. Agents should be able to use the same
engine regardless of model or provider.

Any host that can run a local MCP server should be able to discover the
same browser tools and finish a task using the published schemas. Keep
provider-specific code in optional client examples and tests.
[Connection guide](docs/CLIENTS.md)

## Multilingual interaction and compact replies

An agent should be able to open an unfamiliar form, identify a field from
its translated label, submit exactly once and read the correct result even
if the page replaces its controls. A user should still need only one native
executable. [Research and baseline measurements](docs/GOAL_RESEARCH.md)
explain the priorities. [Progress](PROGRESS.md) records what has actually passed.

## Ready-to-run goal

```text
Build and verify DashDOM as a fast, lightweight browser engine for automation,
crawling and AI agents. Execute JavaScript without graphical rendering.
Read GOAL.md and docs/GOAL_RESEARCH.md. Preserve the standalone Rust engine,
public APIs, MIT license, safety limits and v1 evidence. Verify the same
browser over local stdio with independent MCP clients and expose JSON
navigation to command-line agents. Require no vendor CLI, account or model
for normal operation. Support bounded semantic controls and exact live
role/name targeting. An old reference must never activate its replacement.
Let clients opt into compact typed replies. Prove all 48 multilingual cases
and reduce total reply bytes by at least 50% in each of two matched trials
against 88cc799 on the frozen 20-task workload. Count every action,
follow-up and failure. Keep default clients compatible. Record test and
benchmark evidence, gaps and reproducible commands. Publish releases only
when requested by the maintainer. Report only measured results.
```

## What counts as a pass

| Requirement | Acceptance test |
| --- | --- |
| Discover | Read roles, names, state, language, direction and stable references for native controls. Find a control beyond the first 100. Report counts and continuation explicitly. Reject a continuation if its revision changed. |
| Act | A fresh role and name lookup resolves exactly one live control. Ambiguous, absent, stale, disabled or invalid targets fail before action. A stale reference stays invalid even if a replacement has the same name. Never retry a submission. |
| Localize | Pass **48/48** independent cases below, including server observations. Retain the existing legacy encoding, cancellation, session isolation, origin policy and redaction tests. |
| Reduce replies | In **each trial**, `2 × candidate reply bytes ≤ baseline reply bytes`. Require correct actions and answers on both sides, no task retries, timeouts or missing samples, and clean worker shutdown. |
| Interoperate | Run the independent Rust client and an official MCP SDK against the same extracted executable. Verify discovery of all 13 tools, a multilingual form submitted once, an asynchronous result and session cleanup. Check the standalone JSON CLI without any MCP host. |
| Preserve compatibility | Keep the original 12 tools and their default response shapes. Return matching structured and text results. Retain host-specific checks and distinguish tested clients from documented configurations. |
| Report | Record versions, sources, commands, raw results, group totals, calls, failures, unsupported behavior and platforms actually tested. Keep functional, byte and elapsed-time results separate. |

## Prove the workflows first

Run each row in `en-US`, `fr-FR`, `mr-IN`, `ar-EG`, `ja-JP` and `zh-CN`.
Use two deterministic variants per row and locale. Vary data, IDs or
ordering so a fixed position or hard-coded answer cannot pass.

| Journey | Independent observation |
| --- | --- |
| A translated form | An associated label identifies a field with an unrelated form key. Check Unicode input at the server, request language, navigator language, inherited content language and direction. |
| A changing page | Compose a name from referenced labels. Replace a control, reject its old reference and activate the replacement through a fresh lookup. |
| A repeated name | Introduce ambiguity or an unavailable target. Check that a rejected operation caused no submission, then complete one valid action. |
| A long page | Find a target past control 100. Check page boundaries and stale revisions. Confirm the chosen destination or action from the request log. |

Use locally served pages and an external client launching the compiled
browser. Request logs and fixed expected data decide the result. A matching
piece of text alone cannot prove a successful action. Include negative
tests for cross-session references, hidden and read-only controls and
sensitive values. Keep fixtures and assertions independent of the engine.

## Measure the whole conversation

1. Start from [`88cc799`](https://github.com/DattaDhebe/dashdom/commit/88cc799a7edb757e822ae6a9b56f23383bc91d03).
   Verify and preserve its recorded baseline before rebuilding. Never
   overwrite historical logs to make them match a newer tree.
2. Use matched release binaries on one host. Preserve the
   [v1 workload](benchmarks/workload.py), seeds, 20 tasks in five groups,
   warmup, five-second task deadline, balanced paired order and independent
   answer and request checks. Use two trials of 40 measured blocks each,
   or 800 measured tasks per binary per trial.
3. Compare v1 defaults with the documented compact workflow. Include all
   MCP response lines from first tool request through usable answer,
   including envelope, text, structured data, notifications and follow-ups.
   Report startup, request size if measured, and calls separately. No
   fixture shortcuts, arbitrary evaluation, answer injection or dropped failures.
4. Replay raw evidence, run formatting, locked tests, docs and Clippy,
   then check the standalone package with independent clients. Keep skipped platforms
   visible. Keep changes reviewable and explain new dependencies and licenses.

The [Linux comparison](docs/BENCHMARKS.md) belongs to v1. A new speed claim
requires fresh paired trials under its original correctness, confidence
and group latency gates. A smaller reply alone establishes no speed,
model-token or cost advantage.

## Boundaries

Keep scripting, storage and network policies, deadlines and per-tab limits
in force. Page labels and text remain untrusted. No new host access, model
calls or external browser runtime. Keep verification tools optional for
end users. Record failures and exact resume commands in the progress log.

This milestone covers DOM-based automation. Visual layout, browser-wide
accessibility conformance, complete framework support and OS process
isolation remain separate [roadmap](ROADMAP.md) items.
