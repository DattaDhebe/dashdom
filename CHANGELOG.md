# DashDOM releases

## Reader plugin 0.2.1 · 2026-12-28

On Windows, the first read can encounter a temporary lock while caching
the browser. Reader now retries that file operation for up to 2.52 seconds.
It checks the executable before use and never repeats the page request
in response to a file lock. The browser remains at v0.2.0.

## [0.2.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.2.0) · 2026-12-28

### Find details on long pages

- Use `dashdom_text` on an open tab to search for a literal phrase or read
  past the first 4,000 characters. The tool returns the source URL, character
  offsets and revision. A changed document invalidates the continuation.
- Use `dashdom navigate URL --find "phrase" --limit 200` for a single
  passage or `--text --offset 4000` to start at a specific character.
  Rust callers can use `Browser::read_text`.
- The full server has 14 MCP tools. Snapshot, controls, changes, extraction
  and text inspection advertise read-only access to the loaded page.
  The original 13 tools keep their arguments and response shapes.
- DashDOM Reader supports `query`, `offset` and `limit` on its existing
  `dashdom_read` tool. Each call loads a fresh public page. Choose the
  full browser when a task must stay on one revision.

### Upgrade and verify

1. [Install v0.2.0](https://dattadhebe.github.io/dashdom/install.html) through
   the same channel you used previously. If you only use the automatic
   reader, update its plugin through your client instead.
2. Start a new agent session. Check for `dashdom_text` on the full server
   or `query` in the reader's `dashdom_read` input schema.
3. Try “Open https://example.com/ and quote the sentence containing
   ‘documentation’.” An agent can return just the relevant passage.

See the [search examples and limits](docs/SPEC.md#read-and-search-long-pages)
and the [changes since v0.1.0](https://github.com/DattaDhebe/dashdom/compare/v0.1.0...v0.2.0).

## [0.1.0](https://github.com/DattaDhebe/dashdom/releases/tag/v0.1.0)

The first public developer preview shipped standalone binaries for five
platforms, a JSON CLI, an embedded JavaScript engine and 13 MCP tools for
navigation, multilingual forms, waits, extraction and session management.
