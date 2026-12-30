# DashDOM 1.x and 2.x compatibility

DashDOM 2.0 retains the 1.x CLI and MCP interfaces below. The same
compatibility policy applies to those interfaces throughout 2.x.
The [Rust static reader](RUST.md#compatibility-in-2x) has a separate
contract starting in 2.0. An agent connecting to an existing installation
should inspect
`tools/list` before using optional features. Read the [tool reference](SPEC.md)
for parameter limits and the [client guide](CLIENTS.md) for setup.

## What stays compatible

- **CLI**. Use `dashdom navigate`, `dashdom crawl` or `dashdom mcp`.
  Successful navigation and crawl commands write one JSON result to
  stdout by default. `navigate --markdown` writes Markdown. With
  `--json-errors`, a runtime failure produces a nonzero exit status
  and a diagnostic on stderr. Check its code and stage. Argument
  parsing errors retain the command-line parser's own format.
- **MCP inputs**. All [22 tool names and input schemas](../scripts/v1_contract.json)
  shipped in v0.9.0 form the compatibility baseline. Existing argument
  types, accepted enum values, numeric ranges, array limits and explicit
  defaults remain supported. New arguments to existing tools are optional.
- **MCP results**. For the core reads and actions, consume structured
  content and check `isError`. A full snapshot includes the URL, revision
  and elements. A compact view can omit fields. Use the requested view
  when decoding a result. A stale reference requires a fresh read before
  choosing another action.

Clients should tolerate additional tools and result fields. Treat
references and revisions as opaque values scoped to the live page.
Use diagnostic codes for decisions because hint text may change.
Security fixes can reject previously accepted unsafe operations.
We document migration steps for breaking changes in the
[changelog](../CHANGELOG.md) and reserve those changes for a new major
version.

## What the checks cover

[CI](../.github/workflows/ci.yml) compares advertised inputs against
the independent baseline. The [executable check](../scripts/check_v1_contract.py)
also runs a loopback page through the CLI and MCP. It checks JavaScript
defaults, static reads, text pagination, control summaries, one-page
crawling, snapshot views, extraction, workflows and representative
diagnostics. These are selected response checks. They do not exercise
every combination of arguments or prove that every site works.

### Replay the v1.0.0 clients

Test the candidate executable with Python 3.11+ and Node.js 20+ on PATH.
The [legacy checker](../scripts/check_legacy_clients.py) reads six files
from the [v1.0.0 commit](https://github.com/DattaDhebe/dashdom/tree/a135112c697a57ea57decbb577737683bdc0d5ee)
in local Git history. In a shallow clone, add `--source PATH` pointing to
the root of a separate v1.0.0 checkout. No download is attempted.

```sh
python -B scripts/check_legacy_clients.py target/release/dashdom
```

The checker normalizes CRLF to LF and verifies each file's SHA-256 before
running the original CLI and MCP checks and the original Python and Node
clients in a temporary directory. The client workflow checks named tabs,
form entry, a click, a wait, profile restoration and the sequence of
11 loopback requests. The JSON summary identifies the baseline commit
and candidate executable digest. A pass documents compatibility with
these specific v1.0.0 uses. Check other workflows separately when moving
between major versions.

## Boundaries

The Python [Playwright bridge](../integrations/cdp/PLAYWRIGHT.md),
[isolated workers](../integrations/isolation/), Rust internals and
experimental adapters can evolve separately. Match those helpers to
the executable version. The bridge handles a subset of CDP and
Playwright. There is no layout engine or screenshot output.
The standard binary has no OS sandbox. Choose an appropriate worker
mode and review the [deployment restrictions](../SECURITY.md).
Website compatibility requires separate [measurements](DEVELOPMENT.md#release-criteria).
