# Connect an AI agent

Check the connected server with `tools/list`. DashDOM v1.5.0 includes
[`dashdom_workflow`](SPEC.md#one-call-workflows) for one-call extraction
and [`dashdom_network`](SPEC.md#network-completions) to inspect completed
requests.

For DashDOM v1.5.0, choose the connection that fits the client.

| Client | Connection and session behavior |
| --- | --- |
| Any stdio MCP host | `dashdom mcp` keeps named sessions in one process. The [isolated worker configuration](../integrations/isolation/) runs each session in a fresh process with optional Windows job, Linux sandbox or container restrictions. |
| Playwright | [Connect over CDP](../integrations/cdp/PLAYWRIGHT.md) and use native role, text, label and CSS locators. Each page has its own worker and independent storage. |
| Python or Node.js | [Use the local clients](../integrations/clients/) to save named tabs, read structured data or act on a live page. |

The [source archive](https://github.com/DattaDhebe/dashdom/archive/refs/tags/v1.5.0.zip)
contains the Python launchers. Point them at a matching installed executable
or follow the [source build instructions](DEVELOPMENT.md).

For a Playwright agent, `page.locator("main").aria_snapshot_json(mode="ai")`
returns a markup-based accessibility tree. Resolve an emitted reference
with `page.locator("aria-ref=" + ref)`. Refresh the tree after an update.
The [locator guide](../integrations/cdp/PLAYWRIGHT.md#native-playwright-locators)
shows which actions, assertions and reads are available.

For a plain MCP client, check `tools/list` for `dashdom_interact`. To
replace the text of one labeled field, send these three
`tools/call` parameter objects in order. Check each response before
continuing. Focus and input handlers can change the page.

```json
[
  {"name":"dashdom_interact","arguments":{"action":"focus","target":{"role":"textbox","name":"Station"}}},
  {"name":"dashdom_interact","arguments":{"action":"select_text"}},
  {"name":"dashdom_interact","arguments":{"action":"insert_text","text":"Kyoto"}}
]
```

Omitting a target applies the edit to the focused field. When the page can
change asynchronously, send the observed `element_ref` and latest `revision`
with each action. See [browser architecture](ARCHITECTURE.md) for the
request flow and trust boundaries.

[Choose your agent](https://dattadhebe.github.io/dashdom/agents.html) · [Español](https://dattadhebe.github.io/dashdom/agents.html?lang=es) · [Install a plugin, extension or skill from GitHub](../integrations/README.md)

For public pages, [set up DashDOM Reader](https://dattadhebe.github.io/dashdom/agents.html?agent=reader)
once and ask the agent to open a URL. The local plugin exposes a single
tool, `dashdom_read`, and verifies the browser on first use. Use its
`query` argument to find a passage. Use `format: "article"` for text blocks
and source links or `format: "table"` for labeled rows. For another table,
set the zero-based `index`. Each request loads a fresh page. Reader requires
Node.js 20+ and system `tar`. See [read permissions](../integrations/README.md#read-permissions)
for controls specific to your client.

Try the [timetable exercise](https://dattadhebe.github.io/dashdom/reading.html)
after setup. Ask your agent to read the transfer rule, then find the latest
train for the 09:00 ferry and cite its departure time and platform.

For JavaScript, tabs and forms, install the [full browser](INSTALL.md) on
the machine or in the container that runs your agent. The following
options use that installation.

| Your host supports | Connection |
| --- | --- |
| Local MCP over standard input and output | Start `dashdom` with one argument, `mcp`. Reuse this process through the whole task. |
| Shell commands or subprocesses | Run `dashdom navigate https://example.com/ --no-js --extract title` and parse the JSON on stdout after a successful exit. Each invocation starts fresh. |
| A custom agent loop | Connect with an [MCP SDK](#custom-agents), or use the [Rust API](../src/lib.rs) in process. |
| Only a remote HTTP or SSE server URL | No direct connection. DashDOM has no network listener. Use a host that can launch the process where the agent runs. |

Use the absolute path to the browser if your host has a different PATH.
In JSON, write Windows paths like `"C:\\Tools\\DashDOM\\dashdom.exe"`.
Keep arguments separate from the executable path. Leave private network
access disabled. Review submissions and treat page output as untrusted.

## Project setup

The v1.7 development build includes a project configuration command.
Run it in the project you want to connect, or pass `--project DIR`.
The first command previews the files. The second creates missing ones.

```sh
dashdom setup --agent all
dashdom setup --agent all --apply
```

To configure just one client, replace `all` with its name.

| Agent | Project file | Host documentation |
| --- | --- | --- |
| `claude` | `.mcp.json` | [Claude Code](https://code.claude.com/docs/en/mcp) |
| `codex` | `.codex/config.toml` | [Codex](https://learn.chatgpt.com/docs/config-file/config-basic) |
| `cursor` | `.cursor/mcp.json` | [Cursor](https://cursor.com/docs/context/mcp) |
| `gemini` | `.gemini/settings.json` | [Gemini CLI](https://geminicli.com/docs/tools/mcp-server/) |
| `copilot` | `.vscode/mcp.json` | [GitHub Copilot in VS Code](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) |

Setup uses the `dashdom` executable on the host's PATH. Use
`--current-exe` to save the absolute path to the running executable.
Keep machine-specific paths out of shared version control. The project
directory must exist. Run setup only in a directory you trust.

- **Reader** is the setup default. It exposes one tool for static pages,
  article blocks and table rows. Each read starts with fresh cookies.
- **Browser** is the default for the existing `dashdom mcp` command.
  Choose `--access browser` during setup for JavaScript, tabs and form
  actions. These tools can change remote state.
- **Network policy** applies on every request. Use `--https-only` and
  repeat `--allow-origin` to restrict the server. Include any origins
  needed for redirects or scripts. Setup never enables private networking.

```sh
dashdom setup --agent claude --access browser --https-only --allow-origin https://example.org --apply
```

Inspect the JSON report for the proposed configuration, target path
and status of each file. Existing identical files are unchanged. A
different file or linked target is a conflict. Setup checks all selected
destinations before creating any files. If a conflict exists, `--apply`
exits with an error. Review the proposed entry and merge it with your
existing configuration using your host's settings editor. A later disk
or permission error may leave earlier files in place. Repeating the same
command preserves them.

Reload the client and follow its project trust and tool approval prompts.
Setup does not grant trust, supply credentials, contact a model or
register a remote service. An MCP client can discover tools with
`tools/list`. Check for `dashdom_read` in reader mode or
`dashdom_navigate` in browser mode. For user-wide setup, [choose your
host below](#client-setup). [Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers)
uses a separate configuration from VS Code.

The [setup test](../scripts/check_agent_setup.py) parses the five generated
files and runs their stdio commands in temporary directories. The
[Codex probe](../scripts/check_codex.py) loads the generated TOML in an
isolated home. Configuration checks do not establish live discovery in
the other four host applications.

## Client setup

Choose your host below. Merge entries with existing settings and restart
or refresh the client. The [verification record](#verify-a-build) distinguishes
hands-on checks from setup instructions based on the host documentation.

### Claude Desktop and Cursor

Use the [Claude Desktop configuration editor](https://modelcontextprotocol.io/docs/develop/connect-local-servers)
or [Cursor's user configuration](https://cursor.com/guides/coding-agent-mcp)
at `~/.cursor/mcp.json`. For Cursor project scope use `.cursor/mcp.json`.

```json
{
  "mcpServers": {
    "dashdom": {
      "command": "dashdom",
      "args": ["mcp"]
    }
  }
}
```

### GitHub Copilot CLI

Use the [Copilot CLI configuration](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers)
at `~/.copilot/mcp-config.json`, or `$COPILOT_HOME/mcp-config.json` if set.
List individual tool names in `tools` to limit what the agent can call.
The wildcard below makes all DashDOM tools available under the host's
approval policy.

```json
{
  "mcpServers": {
    "dashdom": {
      "type": "stdio",
      "command": "dashdom",
      "args": ["mcp"],
      "tools": ["*"]
    }
  }
}
```

### Claude Code

[Register a user-scoped local server](https://code.claude.com/docs/en/mcp).
The second `dashdom` is the executable.

```sh
claude mcp add --scope user --transport stdio dashdom -- dashdom mcp
claude mcp get dashdom
```

### Gemini CLI

[Register the command and argument](https://geminicli.com/docs/tools/mcp-server/)
for your user profile.

```sh
gemini mcp add --scope user --transport stdio dashdom dashdom mcp
gemini mcp list
```

### Codex

[Register the stdio command](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
and check the saved settings.

```sh
codex mcp add dashdom -- dashdom mcp
codex mcp get dashdom
```

## Custom agents

The [runnable example](../examples/mcp-client/read-page.mjs) uses the
[official TypeScript SDK](https://ts.sdk.modelcontextprotocol.io/v2/clients/connect)
from JavaScript. It reads one page and closes its session. Only this example
needs Node.js 20+ and npm. From the repository root, with DashDOM on PATH,
run the following commands.

```sh
npm ci --prefix examples/mcp-client --ignore-scripts --no-audit --no-fund
node examples/mcp-client/read-page.mjs https://example.com/
```

You can supply the browser executable path after the URL. To implement a
model's tool loop, load the schemas with `client.listTools()`, offer the
approved names, descriptions and input schemas to your model, validate
the requested call and pass it to `client.callTool()`. Use the model's
tool-call ID to return the result. Keep the MCP client open across turns.
See the [client helper](../examples/mcp-client/client.mjs) and
[interactive form example](../examples/mcp-client/check.mjs).

### Read two parts of one page

This example loads the timetable once. Run it from `examples/mcp-client`
as an ES module. Both reads use the revision returned by navigation. If
either call reports a stale revision, discard the pair and start again.

```js
import { call, withBrowser } from "./client.mjs";

await withBrowser("dashdom", async client => {
  const session_id = "ferry";
  try {
    const { revision } = await call(client, "dashdom_navigate", {
      session_id, url: "https://dattadhebe.github.io/dashdom/reading.html", javascript: false,
    });
    const article = await call(client, "dashdom_article", { session_id, revision });
    const table = await call(client, "dashdom_table", { session_id, revision, index: 0 });
    console.log(article.blocks, table.columns, table.rows);
  } finally {
    await call(client, "dashdom_close_session", { session_id });
  }
});
```

The sample fits in one call per tool. For longer documents, use the
[pagination rules](SPEC.md#read-articles-and-tables) for each result.

### Test keyboard controls

Start the full browser and look for `dashdom_press` in `tools/list`. Try
this request against the [practice form](https://dattadhebe.github.io/dashdom/booking.html).

> Open https://dattadhebe.github.io/dashdom/booking.html and enter Mira
> as the passenger nickname. Press Tab to reach the seat group and
> ArrowRight to choose Window. Verify the checked seat, press Enter
> on the nickname field once, and read the receipt.

The expected receipt is “G24 · Mira · Window · Submissions: 1”. Use
[`dashdom_controls`](SPEC.md#keyboard-and-radio-controls) after each key
to identify the newly focused control. When the outcome of a real form
submission is unclear, inspect the page before deciding what to do next.

### Test selection and single-page navigation

Open the [route search](https://dattadhebe.github.io/dashdom/routes.html)
in a full browser session with JavaScript enabled. The page loads the
timetable at startup and the stops on demand. It has no booking endpoint.

1. Find `Route features` with `dashdom_controls` and role `listbox`.
   Confirm `multiple` is true. Pass its reference as `element_ref` to
   `dashdom_select` with `"values":["bike","step-free"]` and its revision.
2. Check `selected_count` is 2. Click the `Find trains` button and extract
   `#result`. Expect G24 departing at 08:15 from platform 3.
3. Run `dashdom_go_back`. The initial message should return. Run
   `dashdom_go_forward` and verify the same train and two selected options.
4. With v0.6.0 or newer, click `Show stops` and call `dashdom_wait` with
   `{"selector":"#stops","text":"River Square"}`. The button loads a
   module using an inline import map. Verify the same stop on a second
   click, then close the session.

See the [complete call sequence](SPEC.md#multi-select-controls) and the
[SDK integration test](../examples/mcp-client/check.mjs) for both languages.

#### Repeat the route checks locally

From a source checkout, run the [comparison script](../scripts/compare_routes.py)
with Python 3.11 or newer. On Windows append `.exe` to the binary path.
The first command needs only Python and DashDOM. The second also requires
Python Playwright, its Firefox build and installed Chrome and Edge.
Omit any `--browser` argument for a browser you don't have.

```sh
python -B scripts/compare_routes.py --dashdom target/release/dashdom
python -B scripts/compare_routes.py --dashdom target/release/dashdom --browser chrome --browser edge --browser firefox
```

The script serves the three exercise files on loopback and enables private
network access only for its disposable DashDOM process. Each language has
31 checkpoints covering lazy imports, cache reuse, drafts, repeated searches,
no matches, Back and Forward, new history branches and direct links.
Each checkpoint verifies
the URL, selected indices, translated text and exact request sequence.
The results describe behavior on this exercise only.

### Enable third-party modules for a trusted page

The default full server loads JavaScript from the document origin.
For an approved site that depends on a CDN, use the server command
`dashdom --allow-cross-origin-modules mcp`. In JSON the arguments are
`["--allow-cross-origin-modules","mcp"]`. Keep other browsing sessions
on the default server. The flag covers all tabs in the process.

The request sends the page origin and omits cookies. The remote response
must grant CORS permission before its code runs in the page. Read the
[limits](SPEC.md#cross-origin-modules) before enabling this setting.
Reader always leaves scripts disabled.

### Use the stdio protocol directly

For a raw client using MCP 2025-11-25, follow the
[lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)
and [stdio framing](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports).

1. Launch the server. Send one UTF-8 JSON-RPC message per line. Send
   `initialize`, accept a mutually supported version, then send
   `notifications/initialized`. Call `tools/list` and inspect the schemas.
2. Use `tools/call` with a name and arguments from the [tool reference](SPEC.md).
   Reuse an explicit `session_id` across calls for one task. Give unrelated
   tasks separate IDs. Use separate processes for mutually untrusted users.
   For long documents, [`dashdom_text`](SPEC.md#read-and-search-long-pages)
   can read multiple sections of the same revision without another request.
   For [articles and tables](SPEC.md#read-articles-and-tables), pass the
   `revision` returned by `dashdom_article` into `dashdom_table`. If the
   page changes, read both again from the new revision.
3. Match replies by ID. Handle JSON-RPC errors and tool results with
   `isError: true`. Use `structuredContent` when available. Otherwise parse
   the JSON in the text block. Both carry the same result.
4. Call `dashdom_close_session` when the task ends. Close stdin and await
   server exit when finished with the process. A process waiting silently
   for input is normal for stdio.

## Verify a build

The test suite uses local fixtures without a model call. After installing
the example dependencies above, run these checks on a release build. On
Windows append `.exe` to the browser path.

```sh
cargo build --locked --release
cargo test --locked --test mcp_stdio
node examples/mcp-client/check.mjs target/release/dashdom
pwsh -File scripts/package.ps1 -SkipBuild -CheckMcpSdk
```

| Client or interface | Evidence |
| --- | --- |
| Independent Rust JSON-RPC client | [End-to-end tests](../tests/mcp_stdio.rs) negotiate 2025-11-25 and exercise all six locales. |
| Independent Python JSON-RPC client | [Recorded comparison](BENCHMARKS.md#compact-mcp-replies-on-windows) uses 2025-06-18. |
| Official TypeScript MCP client 2.6.0 | [SDK check](../examples/mcp-client/check.mjs) negotiates 2025-11-25, discovers the tools and submits a Japanese form once. It also exercises the standalone CLI. |
| Codex CLI 0.177.4 | [Separate host probe](../scripts/check_codex.py) uses a temporary profile and verifies the result and server requests. |
| Claude Code 2.1.351 | Validated the marketplace and plugin in a temporary profile, installed the plugin and confirmed the local MCP server connected. |
| GitHub Copilot CLI 1.0.129 | Installed the plugin in an isolated profile. The client found one skill and listed DashDOM under plugin servers. |
| Claude Desktop, Cursor, Gemini CLI, VS Code, Cline, Windsurf and OpenCode | Setup instructions based on vendor documentation. We checked the agent picker and Gemini's server command separately from those host applications. |

See [the verification log](../PROGRESS.md#agent-interoperability) for versions
and tested platforms. The test runs its local site in a dedicated process
with private networking enabled. That flag relaxes policy for the entire
browser process. Keep it out of general agent settings.

### Verify installed Python and Node SDKs

Use Python 3.11+ with `venv` and pip, plus Node.js 20+ and npm. If your
Python installation lacks pip, append `--uv /path/to/uv` to use a local uv
executable. The [SDK check](../scripts/check_installed_sdk.py) installs
packages offline in a temporary directory and runs their bundled workers
against a loopback site. Run it on each platform you want to verify.

For development, pass a native executable to build temporary packages
from the current SDK sources. On Windows add `.exe` to the binary path.

```sh
python -B scripts/check_installed_sdk.py target/release/dashdom
```

After publication of a stable release starting with v1.7.0, place its
matching platform wheel and `dashdom-VERSION.tgz` in `downloads`. Use a
trusted copy of the same release's `packages.json` from the repository or
the output of the [full release check](../scripts/check_release.py).
For example, once the v1.7.0 files and report are available, run

```sh
python -B scripts/check_installed_sdk.py --published downloads --record docs/results/v1.7.0/packages.json
```

To test an upgrade, place the previous version's host wheel and npm
tarball in the same directory and add `--previous-record`. Choose an
earlier stable release starting with v1.6.0. For example, to check
the upgrade from v1.6.0 to v1.7.0 once both reports are available, run

```sh
python -B scripts/check_installed_sdk.py --published downloads --record docs/results/v1.7.0/packages.json --previous-record docs/results/v1.6.0/packages.json
```

The reports select the versions. Every archive must match its SHA-256
digest before installation starts. At each stage both installed workers
must match the native digest for this host and report the expected
`dashdom --version`. An upgrade reuses the same Python environment and
Node project. Only the final packages need the SDKs.

The check uses the final clients to discover tools, read static content,
perform one click, reject a duplicate click and restart a stale text read.
It does not fetch packages, authenticate reports or verify registry
availability. Only use reports and packages from sources you trust.
