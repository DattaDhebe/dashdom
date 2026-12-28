# Connect DashDOM from GitHub

[Install DashDOM](../docs/DISTRIBUTION.md) on the machine running your agent.
Check that `dashdom --version` works in the same environment. The integrations
launch `dashdom mcp` over standard input and output. They use the browser on
your PATH, so install browser updates separately.

Use Git and run the commands for your client in a terminal. If you already
configured DashDOM [manually](../docs/CLIENTS.md), keep just one connection.
These commands use this project's public GitHub repository as the catalog.
For manual setup, [choose an agent](https://dattadhebe.github.io/dashdom/agents.html).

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
