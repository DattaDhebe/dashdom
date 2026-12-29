# DashDOM 1.x compatibility

The stable interfaces are the CLI commands and MCP calls described
below. An agent connecting to an existing installation should inspect
`tools/list` before using optional features. Read the [tool reference](SPEC.md)
for parameter limits and the [client guide](CLIENTS.md) for setup.

## What stays compatible

- **CLI**. Use `dashdom navigate`, `dashdom crawl` or `dashdom mcp`.
  Successful navigation and crawl commands write one JSON result to
  stdout. With `--json-errors`, a rejected request exits unsuccessfully
  and reports a diagnostic on stderr. Check its code and stage.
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

## Boundaries

The Python [Playwright bridge](../integrations/cdp/PLAYWRIGHT.md),
[isolated workers](../integrations/isolation/), Rust internals and
experimental adapters can evolve separately. Match those helpers to
the executable version. The bridge handles a subset of CDP and
Playwright. There is no layout engine or screenshot output.
The standard binary has no OS sandbox. Choose an appropriate worker
mode and review the [deployment restrictions](../SECURITY.md).
Website compatibility requires separate [measurements](DEVELOPMENT.md#release-criteria).
