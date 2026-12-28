# Isolated DashDOM workers for MCP

Use this stdio server when each named tab needs its own process. It exposes
the tools from the installed DashDOM binary. Every `session_id` maps to one
worker for the life of that tab. Omitting the name selects `default`.

## Start a native server

Build DashDOM from this checkout to include support for worker-specific
element references and revisions. From the repository root run

```sh
cargo build --locked --release
python3 -B integrations/isolation/serve.py --dashdom target/release/dashdom --max-tabs 4
```

For an MCP host that accepts JSON, replace the example absolute paths with
the actual interpreter, script and binary locations. Use `dashdom.exe` on
Windows.

```json
{
  "mcpServers": {
    "dashdom": {
      "command": "/usr/bin/python3",
      "args": [
        "-B", "/opt/dashdom/integrations/isolation/serve.py",
        "--dashdom", "/opt/dashdom/target/release/dashdom",
        "--max-tabs", "4"
      ]
    }
  }
}
```

Native workers have separate temporary working directories, a minimal
environment and independent browser memory. They run as the broker user
with that account's OS permissions. They have no OS-level resource quotas
or filesystem sandbox. The browser's network policy applies. Reserve
`--allow-private-network` for trusted native fixtures.

## Run a local Linux container per tab

On Linux, build a trusted local image from the Linux release executable.
Stage only the binary in the build context.

```sh
mkdir -p target/isolated-image
cp target/release/dashdom target/isolated-image/dashdom
docker build --file integrations/isolation/Dockerfile --tag dashdom-worker:local target/isolated-image
python3 -B integrations/isolation/serve.py --image dashdom-worker:local
```

The broker uses the operator's Docker CLI. Choose a trusted local Docker
daemon and image. The worker launch uses `--pull=never` and adds no host
mounts. The example image runs as UID and GID 65532. Each container gets
a read-only root filesystem, no additional privileges, all capabilities
dropped, private IPC disabled, one CPU of quota, 768 MiB memory with no
extra swap, 64 processes, 256 file descriptors and no core dumps.

Containers start with `--network none`. For public browsing append
`--public-network` to the broker command. This enables Docker bridge
networking and keeps DashDOM's normal private-address checks. Bridge
networking itself does not restrict egress to public destinations. Use
host network controls when stronger restrictions are required. Container
workers share the host kernel. Keep the broker and Docker socket out of
reach of untrusted clients. Run a separate broker per trust boundary.

## Lifecycle and limits

- The first worker supplies the MCP tool catalog and serves the first
  opened tab. The broker processes requests serially, with four live
  tabs by default. Set `--max-tabs` from 1 through 32. A full broker
  rejects a new tab and leaves existing tabs intact.
- `dashdom_close_page` discards the document and keeps cookies.
  `dashdom_close_session` stops that worker and frees its slot in the
  active tab limit. Reopening a name starts with empty state and new
  references. Never reuse references across broker connections. Restart
  the broker after 65,535 cumulative worker allocations.
- Input is newline-delimited JSON, limited to 256 KiB per frame including
  the newline. Worker replies are limited to 8 MiB per frame. Each tool
  call has a 70-second deadline. Notifications cannot invoke tools. There
  is no in-flight cancellation or concurrent dispatch.
- A worker crash, timeout or lost reply discards that tab. The broker
  never retries. An action may have taken effect before the failure.
  Check the outcome before sending another action. Closing stdin shuts
  down the remaining workers.

## Check isolation

The native tests use a local HTTP fixture. The second command additionally
starts two containers from the trusted local image, checks the running
limits and verifies cleanup. Neither test requires an external website.

```sh
python3 -B integrations/isolation/test_isolation.py --dashdom target/release/dashdom
python3 -B integrations/isolation/test_isolation.py --dashdom target/release/dashdom --image dashdom-worker:local
```

To check the broker with the official Node MCP client, use Node.js 20+
and a Python interpreter on your path. This local test starts two tabs,
updates a form with a nonce-authorized script, closes the first session and
reads the second one again.

```sh
npm ci --prefix examples/mcp-client --ignore-scripts --no-audit --no-fund
node integrations/isolation/check_sdk.mjs python3 target/release/dashdom
```
