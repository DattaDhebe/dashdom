# Verify DashDOM in MCP Inspector

The [official MCP Inspector CLI](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md)
can launch DashDOM v0.9.0 over stdio and call its tools.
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
a temporary configuration for the full stdio server. It uses a separate home
directory and leaves the normal server catalog alone. The temporary
DashDOM process receives `--allow-private-network` to read this local
fixture. The script only navigates to its own loopback page. No model,
provider account, registry submission or public website is involved in
the test.

1. Inspector calls `tools/list`. The check requires all
   [22 expected tools](../../docs/SPEC.md#mcp-contract) with unique names,
   including `dashdom_interact`.
2. In a separate invocation, Inspector calls `dashdom_navigate` with
   `view: "text"` and a 100 ms idle interval. The fixture loads a Japanese
   train route asynchronously using `fetch`.
3. The test checks that structured and text results agree, verifies the
   URL, title and route, and requires exactly one page GET and one data GET.

Each Inspector invocation launches a fresh MCP server. The test confirms
tool discovery and navigation. To try [focus, selection and editing](../../docs/SPEC.md#focus-and-text-editing),
keep one connection open using the [official SDK example](../../examples/mcp-client/check.mjs).
Use the same `session_id` across calls and inspect the returned revision
after each action. See the [architecture guide](../../docs/ARCHITECTURE.md)
for the distinction between a session and a separate worker process.
