# Verify DashDOM in MCP Inspector

The [official MCP Inspector CLI](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md)
can launch a source-built DashDOM over stdio and call its tools.
The [test](check_inspector.py) uses the published launcher in CLI mode.
It requires Node.js 24, npm, Python 3.11+ and a trusted DashDOM executable.

## Install once

Run these commands from the repository root. The npm step needs registry
access or a populated cache. It installs Inspector 2.21.0 in an ignored
directory with dependency installation scripts disabled. The Inspector
version is pinned. Its transitive dependencies can change on reinstall.

```sh
cargo build --locked --release
npm install --prefix target/host-inspector --ignore-scripts --no-package-lock --no-audit --no-fund --no-save @modelcontextprotocol/inspector@2.21.0
```

## Run offline

```sh
python -B integrations/hosts/check_inspector.py target/release/dashdom
```

On Windows append `.exe` to the binary path. If you installed Inspector
in a different npm prefix, add `--prefix PATH`. The runner rejects a
different Inspector version.

The runner starts a temporary loopback HTTP server and passes Inspector
a temporary read-only session configuration. It uses a separate home
directory and leaves the normal server catalog alone. The temporary
DashDOM process receives `--allow-private-network` to read this local
fixture. The script only navigates to its own loopback page. No model,
provider account, registry submission or public website is involved in
the test.

1. Inspector calls `tools/list`. The check requires all 18 expected tools
   with unique names.
2. In a separate invocation, Inspector calls `dashdom_navigate` with
   `view: "text"` and a 100 ms idle interval. The fixture loads a Japanese
   train route asynchronously using `fetch`.
3. The test checks that structured and text results agree, verifies the
   URL, title and route, and requires exactly one page GET and one data GET.

This workflow passed locally with Inspector 2.21.0, Node.js 24.22.3,
npm 11.19.1 and Python 3.13 on Windows x64 using the GNU release build.
Each CLI command launches a fresh MCP server. This check covers discovery
and a live page read. For multi-step interaction in one session, use
the [official SDK example](../../examples/mcp-client/).
