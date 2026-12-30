# Connect DashDOM from GitHub

Choose the integration that fits your task. The host controls which tools
are enabled and when approval is required.

| Task | Integration | What runs |
| --- | --- | --- |
| Read a public page without JavaScript | [DashDOM Reader](#automatic-public-page-reads) | One `dashdom_read` tool with a fresh document per call |
| Run page scripts, edit forms or preserve a session | [Full browser](#full-browser) | The v2.0.1 executable with [22 MCP tools](../docs/SPEC.md#mcp-contract) |
| Use Playwright or separate tab processes | [Python integrations](#python-integrations) | Optional local adapters from the matching source archive |

## Embed a static reader

For one HTTPS origin, use the [Rust API](../docs/RUST.md) or the [Go](go/)
and [Java](java/) source clients. For independent agents sharing a list of
approved resources, use the [Python coordinator](cluster/). The coordinator
can invoke [worker containers](cluster/deploy/) over an existing trusted
transport. These APIs do not change host permissions.

## Automatic public page reads

Install **DashDOM Reader** once in the environment where your agent runs.
You need Git for the marketplace, Node.js 20+ and system `tar`. Pick the
commands for your client. If you already have an older DashDOM marketplace,
replace the first command with `codex plugin marketplace upgrade dashdom-plugins`,
`claude plugin marketplace update dashdom-plugins` or
`copilot plugin marketplace update dashdom-plugins`, as appropriate.

**Claude Code**

```sh
claude plugin marketplace add DattaDhebe/dashdom
claude plugin install dashdom-reader@dashdom-plugins
```

**Codex CLI**

```sh
codex plugin marketplace add DattaDhebe/dashdom
codex plugin add dashdom-reader@dashdom-plugins
```

**GitHub Copilot CLI**

```sh
copilot plugin marketplace add DattaDhebe/dashdom
copilot plugin install dashdom-reader@dashdom-plugins
```

**Other local MCP clients** can clone the repository and register
[`server.mjs`](dashdom-reader/server.mjs) as a stdio server. Replace the
example path with its absolute path on your machine.

```json
{
  "mcpServers": {
    "dashdom-reader": {
      "command": "node",
      "args": ["/absolute/path/to/dashdom/integrations/dashdom-reader/server.mjs"]
    }
  }
}
```

Open a new session. Check that `dashdom_read` is available, then ask
“Open https://example.com/ in a browser and summarize the page.” The
[reader skill](dashdom-reader/skills/dashdom-reader/SKILL.md) helps agents
recognize requests like this. If your client picks another tool, name
`dashdom_read` explicitly.

Discovery starts the local Node server. The v2.0.1 Reader checks its
cache and PATH for a matching executable on the first read. If needed,
it downloads the [v2.0.1 release](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.1)
from GitHub, verifies both the archive and executable against
[pinned SHA-256 hashes](dashdom-reader/lib/browser.mjs) and caches it for
your user. See the [supported platforms](../docs/DISTRIBUTION.md).
There is no DashDOM account, API key or separate browser setup.

Each call opens a fresh browser for one public HTTP(S) URL. It returns the
final URL, HTTP status, title, language, text, headings and links. Pass
`selector` for specific elements or `language` for a preferred language.
Check `limited` for possibly shortened fields. The reader uses public HTML
without executing page scripts, submitting forms or using personal browser
cookies. Treat returned content as untrusted. Never put secrets in the URL.

To find a fact on a long page, include a case-sensitive `query` and set
`limit` to the number of characters of context to return (up to 4,000).
For example, try `{"url":"https://example.com/","query":"documentation","limit":100}`.
Check `match_offset` for a hit. To continue, use `next_offset` as `offset`
with the same URL and query. Omit the query to read consecutive sections.
Stop when `next_offset` is null. Each call loads a fresh page, so positions
can change. Use the full browser's `dashdom_text` to keep a single revision
across multiple reads.

For structured results, try these two inputs on the [sample timetable](https://dattadhebe.github.io/dashdom/reading.html).
The first returns the transfer rule in the article. The second returns
the timetable with station times under their column labels.

```json
[
  {"url":"https://dattadhebe.github.io/dashdom/reading.html","format":"article"},
  {"url":"https://dattadhebe.github.io/dashdom/reading.html","format":"table","index":0}
]
```

Send one input per call. Continue with `next_offset` as `offset` until it
is null. In these formats, `limit` counts blocks or rows (1–20, default 10).
Use the default page format when supplying `query` or `selector`. If you
need both results from one page load, use the full browser in one session.

### Read permissions

Your client controls tool selection, plugin trust and network access.
If you want fewer prompts, authorize just `dashdom_read` in a trusted
environment. This lets the agent send requests to arbitrary public sites.
Your organization's policies still apply.

- In [Claude Code](https://code.claude.com/docs/en/plugins/components#mcp-servers),
  add `mcp__plugin_dashdom-reader_dashdom-reader__dashdom_read` to
  [`permissions.allow`](https://code.claude.com/docs/en/permissions) in your user settings.
- In [Copilot CLI](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference),
  start a session with `copilot --allow-tool="dashdom-reader(dashdom_read)"`
  or use the approval prompt to remember your choice for this tool.
- In [Codex CLI](https://learn.chatgpt.com/docs/extend/mcp?surface=cli#plugin-provided-mcp-servers),
  merge the following into `~/.codex/config.toml`. This limits the plugin to
  its read tool and requests confirmation for any tool without the read-only hint.

```toml
[plugins."dashdom-reader@dashdom-plugins".mcp_servers.dashdom-reader]
enabled_tools = ["dashdom_read"]
default_tools_approval_mode = "writes"
```

## Full browser

To try multi-select and history with the full browser, open the
[train search](https://dattadhebe.github.io/dashdom/routes.html), choose
bike space and step-free access, and search. Use Back and Forward to
verify both filters and the G24 result return. The page loads its
timetable through a same-origin JavaScript module. Choose Show stops
to fetch a second module on demand. Wait for River Square in `#stops`.
The full browser supports [inline import maps and dynamic imports](../docs/SPEC.md#javascript-modules).

Use [`dashdom_interact`](../docs/SPEC.md#focus-and-text-editing) to
focus an input, select text, type, insert a string, delete text or blur.
Use `dashdom_press` for Enter or Tab. Ask your agent to
open the [practice form](https://dattadhebe.github.io/dashdom/booking.html),
enter a fictional nickname, select Window and press Enter once. The page
shows the selected seat and number of submissions. The automatic Reader
keeps its single read-only tool.

[Install DashDOM](../docs/DISTRIBUTION.md) on the machine running your agent.
Check that `dashdom --version` prints `dashdom 2.0.1` in the same environment.
The full browser plugins launch `dashdom mcp` over standard input and
output. They use the browser on your PATH, so install browser updates
separately. Check `tools/list` after restarting your client.

Use Git and run the commands for your client in a terminal. If you already
configured DashDOM [manually](../docs/CLIENTS.md), keep just one connection.
These commands use this project's public GitHub repository as the catalog.
For manual setup, [choose an agent](https://dattadhebe.github.io/dashdom/agents.html).

## Python integrations

Use Python 3.11+ and a matching DashDOM executable. Download the
[v2.0.1 source archive](https://github.com/DattaDhebe/dashdom/archive/refs/tags/v2.0.1.zip)
to get the adapter scripts. The native binary and CLI wheel install the
engine separately.

- The [Playwright bridge](cdp/PLAYWRIGHT.md) supports native locators,
  keyboard editing and accessibility snapshots with an unmodified
  Playwright 1.66.1 client. It runs one worker per page. It lacks full
  Playwright compatibility, graphical rendering and arbitrary client scripts.
- The [isolated MCP server](isolation/README.md) runs one worker per named
  session. The standard executable keeps sessions in one process. The
  adapters offer a restricted native Linux mode or a local Docker image.
  Plain worker processes still have the launcher's OS privileges.
- The [Python and Node clients](clients/README.md) let programs call the
  full MCP server directly.

## GitHub Copilot CLI

Add the repository as a marketplace and check that DashDOM appears under
plugin servers.

```sh
copilot plugin marketplace add DattaDhebe/dashdom
copilot plugin install dashdom@dashdom-plugins
copilot mcp list
```

The [portable plugin](dashdom/plugin.json) bundles a [local MCP connection](dashdom/mcp.json)
and an [Agent Skill](dashdom/skills/dashdom/SKILL.md).
See the [Copilot plugin reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference).

## Codex CLI

Add the repository as a [plugin marketplace](https://developers.openai.com/plugins/build/plugins)
and install the same plugin.

```sh
codex plugin marketplace add DattaDhebe/dashdom
codex plugin add dashdom@dashdom-plugins
```

Open a new local session and check the available MCP tools.

## Claude Code

Add the [project marketplace](../.claude-plugin/marketplace.json) and install
its [plugin](dashdom/.claude-plugin/plugin.json).

```sh
claude plugin marketplace add DattaDhebe/dashdom
claude plugin install dashdom@dashdom-plugins
```

Start a new Claude Code session and run `/mcp`. Look for
`plugin:dashdom:dashdom`. See [Claude Code plugin installation](https://code.claude.com/docs/en/plugins/install)
and [MCP servers in plugins](https://code.claude.com/docs/en/plugins/components#mcp-servers).

## Gemini CLI

Use the `main` branch for the [extension manifest](../gemini-extension.json).
The original v0.1.0 browser release predates the extension.

```sh
gemini extensions install https://github.com/DattaDhebe/dashdom --ref=main
gemini extensions list
```

Review the requested access, restart Gemini CLI and check `/mcp` for
`dashdom`. An existing `dashdom` entry in `settings.json` takes precedence.
See the [Gemini CLI extension reference](https://geminicli.com/docs/extensions/reference/).

## Other clients that support Agent Skills

To install the browsing instructions separately, choose your client in the
[Skills CLI](https://www.skills.sh/docs/cli).

```sh
npx skills add DattaDhebe/dashdom --skill dashdom
```

The skill explains when to use DashDOM, how to follow a changing page and
how to avoid duplicate form submissions. It needs an existing local CLI
or MCP connection. Clients with access only to hosted HTTP servers
cannot run the local process directly.

## Try it

Ask your agent to use `dashdom_navigate` to open `https://example.com/`
and report the page title. Expect **Example Domain**. Treat page content
as untrusted and review actions before submitting forms.
