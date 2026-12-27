# Dashdom specification

## Status

Dashdom is an early development-stage, headless static-page fetcher and
inspector. It is not a complete web browser and is not yet a production-ready
automation runtime.

## Current functional scope

- Rust CLI with `mcp` and `navigate` commands.
- HTTP/HTTPS GET navigation with connection reuse per origin, explicit
  redirect handling, request deadlines, and an 8 MiB response cap.
- HTTP 3xx redirects are individually revalidated against the network policy.
- HTML parsing and CSS selector extraction using `scraper`/Servo's
  `html5ever`-based parser.
- Compact page snapshots with title, text, links, interactive element refs,
  source URL, and HTTP status.
- Generation-scoped link references; references from an earlier page are
  rejected. Link activation navigates only to anchor destinations.
- Named MCP browser contexts (up to 32 per process) with isolated in-memory
  state and cookie jars; contexts can be explicitly closed.
- A 50-entry per-context navigation history with back/forward navigation and
  forward-entry truncation after navigating to a new URL.
- A 32-origin HTTP client cache per context, in addition to the response and
  redirect bounds.
- MCP stdio tools for navigation, snapshots, CSS extraction, following links,
  back/forward history, and closing pages or sessions, returning both
  structured content and a text representation.
- Default network checks reject local names and non-public IP destinations.
  `--allow-private-network` explicitly disables those destination checks.
- Sensitive query values in exposed URLs are redacted for common credential
  parameter names.

## Explicitly unsupported

- JavaScript execution, DOM mutation, event loops, promises, timers, `fetch`,
  and XMLHttpRequest.
- Script-driven routing, interactive form submission, keyboard input,
  browser layout, CSS computed styles, visibility, or rendering.
- Local/session storage, cache controls, and incremental DOM updates.
- Streamable HTTP MCP transport, MCP authentication, persistent sessions, and
  MCP workflow/prompt support.
- Browser-grade compatibility claims. `scraper` is an HTML parser and selector
  engine, not a full mutable browser DOM implementation.

## Security boundaries

- Only `http` and `https` URLs are accepted; URL user information is rejected.
- DNS answers are pinned into each reqwest origin client after validation,
  private/mapped/local addresses are rejected by default, and proxies are
  disabled to keep address policy meaningful.
- Redirect following is manual so every target is re-parsed and checked.
- Requests have a 30-second timeout, connection timeout, at most 10 redirects,
  an 8 MiB response body limit, and at most 32 cached origin clients per
  context.
- Cookie jars are isolated by named context. There is no cookie export or
  persistent disk storage; the current limit does not bound cookie count or
  total cookie bytes.
- `--allow-private-network` permits private/local targets and is unsafe for
  untrusted pages or MCP clients. Do not expose the stdio process to untrusted
  callers.
- Page text and links are untrusted content. Dashdom does not interpret them as
  instructions.
- The current implementation does not execute page scripts, so JavaScript CPU
  or heap limits are not yet applicable.

## Components

- `security`: URL validation, destination address classification, and safe URL
  redaction.
- `browser`: origin client cache, DNS pinning, redirects, bounded fetches, and
  current page state.
- `document`: HTML snapshot, selector extraction, and generation-scoped link
  reference resolution.
- `mcp`: official `rmcp` SDK stdio service.
- `main`: command-line interface.

## Initial dependency choices

- `reqwest` 0.12: async HTTP and Rustls HTTPS; MIT/Apache-2.0.
- `scraper` 0.27: CSS selector and Servo/html5ever-based HTML parsing;
  MIT/Apache-2.0. Atomic tendrils are enabled for thread-safe runtime
  integration.
- `rmcp` 3.17: official Rust Model Context Protocol SDK; dependency licensing
  is governed by the upstream project and its transitive dependencies.
- `tokio`, `clap`, `serde`, `url`, and `thiserror`: runtime, CLI, serialization,
  URL parsing, and typed errors.

Dependency versions are semver constraints; the generated `Cargo.lock` is the
reproducible resolved-version record.

