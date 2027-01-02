# Install DashDOM

Read a value computed by page JavaScript with one local executable.
**DashDOM v2.2.0** includes a JSON CLI, QuickJS and a Model Context
Protocol (MCP) server. It runs without Chrome, a model account, an API
key or a language runtime. It does not draw the page.

Choose a download for your platform from the
[v2.2.0 release](https://github.com/DattaDhebe/dashdom/releases/tag/v2.2.0).
The release run built and attested the native archives, MCP bundle and npm
archive. The [v2.2.0 installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/53285836976)
also verified native wheel installs on all five supported platforms and
published the wheel, Linux packages and WinGet archive. See the
[release assets](https://github.com/DattaDhebe/dashdom/releases/tag/v2.2.0).
Earlier native installation checks and their saved reports are documented in
[the install verification record](results/launch/installs/README.md).
Windows ARM64 has no native release ZIP.

## Verify the download

Choose `x86_64` for Intel or AMD x64 and `aarch64` for ARM64.
Linux builds require glibc 2.35 or later. Windows builds target x64. Download the checksum
file listed below for your package.

| Package | Checksum file |
| --- | --- |
| Native ZIP or tar.gz | Matching `.sha256` file or [SHA256SUMS](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/SHA256SUMS) |
| [MCP bundle](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0.mcpb) or [Node.js archive](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0.tgz) | `SHA256SUMS` |
| Python wheel, Debian, RPM or local WinGet manifest archive | [SHA256SUMS-installers](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/SHA256SUMS-installers) |
| Docker archive | Matching `.sha256` file |

The release includes a CycloneDX inventory of locked Rust sources.
Check the [signed build provenance](https://github.com/DattaDhebe/dashdom/blob/v2.2.0/docs/DEVELOPMENT.md#source-inventory-and-signed-provenance)
for a primary download before using it.
Compare the SHA-256 of your download with the entry for that filename.
Use `Get-FileHash -Algorithm SHA256 FILE` on Windows, `sha256sum FILE` on
Linux or `shasum -a 256 FILE` on macOS. After verification, import the
bundle in your MCP host or run `npm install -g --ignore-scripts ./dashdom-2.2.0.tgz`.
See the [package manager guide](https://github.com/DattaDhebe/dashdom/blob/main/docs/DISTRIBUTION.md)
for the currently published versions.

For a native ZIP or tar.gz archive, keep its matching `.sha256` file
in the same directory. From that directory, use the command
for your platform, replacing `FILE` with the full archive name including
`.zip` or `.tar.gz`.

| Platform | Check |
| --- | --- |
| Windows PowerShell | `Get-FileHash -Algorithm SHA256 .\FILE` |
| Linux | `sha256sum -c FILE.sha256` |
| macOS | `shasum -a 256 -c FILE.sha256` |

On Windows, compare the displayed hash with the first field of `FILE.sha256`,
ignoring letter case. On Linux and macOS, look for `OK`. Stop if the check
fails. The checksum verifies file integrity. Obtain it from a trusted source.

## Run the executable

Extract the verified archive into a new directory you control. Open a terminal
**inside the extracted folder**, alongside `dashdom.exe` or `dashdom`.
The version check works offline and should print `dashdom 2.2.0`.
The second command reads the public DashDOM timetable.

**Windows PowerShell**

```powershell
.\dashdom.exe --version
.\dashdom.exe navigate "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free" --extract "#result"
```

**Linux and macOS**

```sh
./dashdom --version
./dashdom navigate "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free" --extract "#result"
```

Look for `G24 · 08:15 → 08:45 · Platform 3` in `elements[0].text`.
Add `--no-js` to see the initial `Loading timetable…` instead.
For an offline test with a local HTML fixture and a previously downloaded
archive, use the [verification script](https://github.com/DattaDhebe/dashdom/tree/main/docs/results/launch/installs/#repeat-the-checks).

## Connect your agent

Keep the verified executable in a permanent location. Add its directory
to PATH or replace `dashdom` below with the absolute path. Run setup from
**your trusted project**. In PowerShell, prefix a quoted executable path
with `&`. Choose one profile per project.

**Reader, the setup default.** Preview `.codex/config.toml` without
writing anything. Expect `["mcp","--access","reader"]`. Reader exposes
only `dashdom_read`, which fetches the original HTML without running scripts.

```sh
dashdom setup --agent codex --current-exe
```

If the preview is correct, run `dashdom setup --agent codex --current-exe --apply`.

**Browser, opt in for JavaScript and actions.** In a fresh project, preview
the broader profile. Expect `["mcp","--access","browser"]`.

```sh
dashdom setup --agent codex --current-exe --access browser
```

After review, run `dashdom setup --agent codex --current-exe --access browser --apply`.
Existing configurations are preserved. Review any conflicts manually.
Your host controls approval. See the [other clients](https://github.com/DattaDhebe/dashdom/blob/main/docs/CLIENTS.md#project-setup).

Choose **stdio** in a host that supports local MCP servers. Use the absolute
executable path as the command. Supply `mcp --access reader` for static
reads or `mcp --access browser` for full access. Bare `dashdom mcp` also
opens the full server. The host manages the process. No URL, API key or
particular AI provider is required. Hosts limited to remote URLs cannot
connect directly.

For clients that use `mcpServers`, add the entry below, replacing
`dashdom` in `command` with the path if the executable is outside PATH.
Escape Windows backslashes in JSON, for example `"C:\\Tools\\dashdom.exe"`.

```json
{
  "mcpServers": {
    "dashdom": { "command": "dashdom", "args": ["mcp", "--access", "reader"] }
  }
}
```

If the client has its own configuration format, use its server registration
screen or CLI with the same command and argument. Start a fresh session
and check `tools/list`. Reader should list just `dashdom_read`.
For the following interactive examples change `reader` to `browser`.
The full v2.2.0 server exposes
[22 tools](https://github.com/DattaDhebe/dashdom/blob/main/docs/SPEC.md#mcp-contract), including `dashdom_navigate` and
`dashdom_interact`. A host can limit the tools it shows. Try this request.

> Use DashDOM to open https://example.com/ with JavaScript disabled.
> Return the heading and link destinations, then close the browser session.

An agent with terminal access can instead run the `navigate` command
above and read stdout as JSON. Each CLI invocation starts a fresh browser.
Use a persistent MCP connection for a multi-step task.

Use `dashdom_article` for headings, paragraphs and source links or
`dashdom_table` for a table's caption, columns and rows. Both read the
loaded page. Start with `{"limit":5}`. Use the returned revision and
`next_offset` as `offset` to continue. The CLI equivalents are
`dashdom navigate URL --article` and `dashdom navigate URL --table 0`.
Check `truncated` before quoting a block or treating a value as complete.

Use `dashdom_text` on a loaded page to read beyond the snapshot.
Ask for `{"query":"Total","limit":160}` to find a
literal phrase with context, or omit the query to read from the start.
Continue with the returned `revision` and `next_offset` as `offset` until
`next_offset` is null. Restart from zero if the page changes.

Use `dashdom_controls` for translated field labels and button names.
When several controls match, inspect their references before choosing.
Use the original reference to act on a specific node, or a fresh
`target` with a role and name to resolve a unique live control. For example,
`{"target":{"role":"textbox","name":"都市"},"value":"東京","view":"summary"}`
fills a field through `dashdom_fill` and returns the source URL and revision.
Check the result before submitting a form. Hidden or disabled targets
can fail even when they appear in an earlier snapshot.

Use [`dashdom_interact`](https://github.com/DattaDhebe/dashdom/blob/main/docs/SPEC.md#focus-and-text-editing) for focus, blur,
text selection, insertion, typing and deletion. Keep the same session and
check the latest revision after each action. Use `dashdom_press` for Tab,
arrows or Enter. Enter can submit a form.

## Optional Python integrations

The Python adapters are separate from the native executable. Use your
matching checkout or the [v2.2.0 source archive](https://github.com/DattaDhebe/dashdom/archive/refs/tags/v2.2.0.zip).
The Python wheel includes the CLI and Python SDK. The npm archive
includes the Node client and TypeScript declarations. See the
[SDK guide](https://github.com/DattaDhebe/dashdom/blob/main/integrations/clients/README.md)
for offline installation and one-page reads.

With Python 3.11+ and the executable on PATH, run the following from
the extracted source root to start a separate worker for each MCP tab.

```sh
python -B integrations/isolation/serve.py --dashdom dashdom
```

If your executable is outside PATH, supply its absolute path instead.
See the [isolated server guide](https://github.com/DattaDhebe/dashdom/blob/main/integrations/isolation/README.md)
for worker modes and the [Playwright guide](https://github.com/DattaDhebe/dashdom/blob/main/integrations/cdp/PLAYWRIGHT.md)
for the pinned client, WebSocket dependency and native locator support.
The Playwright adapter supports a subset of browser operations.

## Compatibility and safety

- DashDOM supports HTML, CSS selectors and a subset of JavaScript browser
  APIs, including [same-document history and JavaScript modules](https://github.com/DattaDhebe/dashdom/blob/main/docs/SPEC.md#single-page-navigation).
  Some applications will fail to load. There is no graphical window,
  layout engine or screenshot support.
- `dashdom navigate` runs page scripts by default and allows same-origin
  requests. Use `navigate --no-js` or set `javascript` to `false` in
  `dashdom_navigate` for static pages. Crawls require `--javascript` to
  run scripts. The optional `--max-scripts` sets 1–256 slots per page
  (default 64). Treat page content as untrusted and review form submissions.
- Modules load from the page origin by default. For a trusted site that
  needs a CDN, start the full server with `dashdom --allow-cross-origin-modules mcp`.
  This permits requests to foreign hosts and sends the page origin.
  The response must pass the [module CORS check](https://github.com/DattaDhebe/dashdom/blob/main/docs/SPEC.md#cross-origin-modules).
  Allowed code runs with the privileges of the page.
- Private and loopback destinations are blocked by default. Reserve
  `--allow-private-network` for trusted local fixtures.
- Standard MCP tabs have separate in-memory state and share a process.
  The executable has no built-in OS sandbox. The optional Python adapters
  support restricted Linux workers, Windows Job Objects and Docker.
  Windows job limits retain the account's file and network permissions.
  Review the
  [deployment limits](https://github.com/DattaDhebe/dashdom/blob/main/SECURITY.md) before processing untrusted pages.

Keep `LICENSE` and `THIRD-PARTY-NOTICES.txt` with redistributed copies.
