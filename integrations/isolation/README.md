# Isolated DashDOM workers for MCP

Use this stdio server when each named tab needs its own process. It exposes
the tools from the installed DashDOM binary. Every `session_id` maps to one
worker for the life of that tab. Omitting the name selects `default`.
For stateless public reads, [start a fresh sandbox per request](#isolated-reads-on-linux).

## Choose what an agent can do

| Need | Broker setting |
| --- | --- |
| Limit available actions and log decisions without arguments | [`--allow-tools` and `--audit-tools`](PERMISSIONS.md) |
| Leave no reusable browser session after a workflow | [`--disposable`](DISPOSABLE.md) |
| Limit destinations or give each named tab its own origin | [`--allow-origin` or `--site`](ORIGINS.md) |
| Lower per-worker CPU and memory limits on Linux or Windows | [`--cpu-seconds` and `--memory-mib`](REPORT.md) |
| Apply CPU and file limits on macOS | [`--macos-limits`](REPORT.md#macos-worker-limits) |

Use one broker per trusted client. Any client on that connection can
address its named tabs. A worker's operating system restrictions depend on
the selected mode. Check them with the [local report](REPORT.md).
An [independent review](REVIEW.md) is pending.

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

Default native workers have separate temporary working directories, a minimal
environment and independent browser memory. They run as the broker user
with that account's OS permissions. They have no OS-level resource quotas
or filesystem sandbox. The browser's network policy applies. Reserve
`--allow-private-network` for trusted native fixtures.

## Native Windows jobs

Use `--windows-job` with CPython 3.11+ on Windows to limit each tab's
resources and lifetime. Supply a trusted native DashDOM executable.

```powershell
python -B integrations/isolation/serve.py --dashdom target/release/dashdom.exe --windows-job
python -B integrations/isolation/test_isolation.py --dashdom target/release/dashdom.exe --windows-job -v
```

The broker starts the executable with empty input pipes. It assigns a
separate unnamed [Windows Job Object](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)
and queries membership and the configured limits before sending the MCP
handshake. A missing or mismatched quota stops initialization. Each job permits one active process,
up to 768 MiB of committed process memory and 120 seconds of cumulative user-mode
CPU time. The broker holds the only job handle. Closing that handle, including
when Windows ends the broker, terminates the worker. The test queries the
active limits, exercises the process quota and verifies cleanup.

Windows [checks the CPU limit periodically](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_limit_information).
The broker also samples [cumulative user time](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes)
through the assigned worker's process handle at 100 ms intervals. It
stops the worker if the limit has been reached or accounting fails.
Scheduling delays and multiple busy threads can cause overshoot. The
[expiry test](test_expiry.py) checks that a short CPU budget interrupts
a bounded local computation. A memory limit can cause an allocation
to fail without terminating a process. If the worker exits, the broker
discards its tab and reports the interrupted operation without replaying it.

If assignment fails, the broker stops the child before sending any requests.
An incompatible [parent job](https://learn.microsoft.com/en-us/windows/win32/procthread/nested-jobs)
can prevent assignment. The option cannot be combined with `--image` or
`--linux-sandbox`. Windows jobs leave the user's filesystem permissions and
the browser's network policy unchanged. Use a separate OS account or a
restricted container for stronger filesystem isolation.

## Native Linux sandbox

Use `--linux-sandbox` for a restricted native worker on x86_64 or
aarch64 Linux.
Run as an unprivileged user with 64-bit Python 3.11+, Landlock ABI 4+
enabled and `libseccomp.so.2`. The launcher targets Ubuntu 24.04's glibc
paths. A missing kernel feature, filter, required library or executable
stops worker initialization. There is no retry in ordinary native mode.

```sh
python3 -B integrations/isolation/serve.py --dashdom target/release/dashdom --linux-sandbox
python3 -B integrations/isolation/test_isolation.py --dashdom target/release/dashdom --linux-sandbox -v
```

The [launcher](linux_sandbox.py) sets `no_new_privs` before installing
the following restrictions in a fresh single-threaded process.

- [Landlock](https://docs.kernel.org/userspace-api/landlock.html) allows
  opening only the selected binary, the system loader, individual runtime
  libraries and resolver configuration files for reading. The runtime loader
  and libraries must be regular files owned by root with no group or other
  write permissions. Execution is
  limited to the binary and loader. There is no writable directory.
  The browser retains its inherited stdio pipes.
- [libseccomp](https://github.com/seccomp/libseccomp) blocks new processes
  while allowing worker threads. The filter also blocks UNIX socket
  creation, ptrace, namespace changes and selected file metadata changes.
- Before starting DashDOM, the launcher reads back CPU affinity, resource
  limits, the no-new-privileges bit and seccomp filter mode. Any missing
  restriction stops startup. Each worker can use at most two eligible logical CPUs and 120 cumulative
  CPU seconds for the lifetime of the tab. Hard limits cap virtual address
  space at 1 GiB and open file descriptors at 256. Tokio uses two worker
  threads. Other helper threads share those limits. Use Docker when a
  per-tab PID limit is required. File growth and core dumps are disabled.
  Stricter inherited limits are preserved. The [parent-death signal](https://man7.org/linux/man-pages/man2/PR_SET_PDEATHSIG.2const.html)
  terminates the worker when its spawning thread exits.

The browser retains the native outbound network policy. Landlock denies
explicit TCP bind. These controls share the host kernel, network and PID
namespace. Filesystem metadata such as path existence can remain visible.
Use separate OS accounts and host egress controls where required.
`--linux-sandbox` and `--image` are mutually exclusive. The Linux test
checks actual denied operations on temporary fixtures, process limits
after exec and tab isolation under the same restrictions.

## Isolated reads on Linux

Use `--isolated-reads` for authorized public pages where one request
should leave no reusable browser state. This mode requires the native
Linux sandbox above and a DashDOM binary with `--https-only` support.
It rejects private networking, Docker and Windows job flags. An older
binary or unavailable kernel feature fails startup.

```sh
python3 -B integrations/isolation/serve.py --dashdom target/release/dashdom --isolated-reads
```

The broker closes its discovery worker immediately. Each tool call gets
a new sandbox and temporary directory, discarded before the broker sends
the response, including on failure. Reusing a `session_id` never reuses a
process, cookies or page history. There are no open tabs to manage.
The broker processes one read at a time and never retries.

Only two tools are listed. Supply an absolute URL starting with `https://`
on the default HTTPS port. Both tools accept an optional language tag.

| Tool | Example arguments |
| --- | --- |
| `dashdom_navigate` | `{"url":"https://example.org/","view":"text"}` |
| `dashdom_workflow` | `{"url":"https://example.org/","selector":"h1","limit":5}` |

Navigation defaults to `text`. Other views are `markdown`, `overview` and
`summary`. The static workflow accepts a CSS selector and a limit of 1 to
100 results. JavaScript is forced off. Enabling scripts, filling fields,
submitting forms and sending unknown arguments are rejected before any
request is sent to a browser.

The engine checks HTTPS and its public address policy, including on
redirects. Landlock separately restricts new TCP connections to destination
port 443. This can prevent a resolver from falling back to TCP for DNS.
The port rule does not filter UDP, authenticate destinations or limit
redirects to one site. For narrower network access, enforce egress rules
on the host. This mode still shares a kernel and broker. Use an independent
deployment per trust boundary. A GET can reveal data to a site or cause a
server-side effect. Only request URLs that the caller is authorized to read.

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
daemon and image. The host must support private cgroup namespaces and
Docker API 1.41 or later. The broker [creates the container](https://docs.docker.com/reference/cli/docker/container/create/)
with `--pull=never`, inspects the saved configuration, then
[starts the verified container ID](https://docs.docker.com/reference/cli/docker/container/start/).
It rejects volumes, mounts, additional devices, published ports and
incompatible settings before sending browser input. It never falls back
to a native worker. It overrides Docker CLI proxy defaults with empty
values and checks for nonempty proxy variables in the container environment.
Other environment variables from the trusted image remain. Image health checks
are disabled. The [Docker logging driver](https://docs.docker.com/engine/logging/configure/)
is `none` to keep MCP replies out of container logs.

The selected executable runs as UID and GID 65532. Each container gets
a read-only root filesystem, no additional privileges, all capabilities
dropped, a private cgroup namespace, IPC mode `none`, one CPU of quota, 768 MiB memory with no
extra swap, 64 processes, 256 file descriptors and 120 CPU seconds per
process. File growth and core dumps are disabled. The policy check uses
the daemon's reported configuration. Runtime enforcement depends on the
host kernel and Docker daemon.
Docker removes exited containers automatically. On Linux a separate
guard watches for broker exit and requests removal of its individual
worker on unexpected EOF. This cleanup requires a responsive Docker daemon.

Containers start with `--network none`. For public browsing append
`--public-network` to the broker command. This enables Docker bridge
networking and keeps DashDOM's normal private-address checks. Bridge
networking itself does not restrict egress to public destinations. Use
host network controls when stronger restrictions are required. Container
workers share the host kernel. Keep the broker and Docker socket out of
reach of untrusted clients. Run a separate broker per trust boundary.

## Lifecycle and limits

- In tab mode the first worker supplies the MCP tool catalog and serves the first
  opened tab. The broker processes requests serially, with four live
  tabs by default. Set `--max-tabs` from 1 through 32. A full broker
  rejects a new tab and leaves existing tabs intact.
- `dashdom_close_page` discards the document and keeps cookies.
  `dashdom_close_session` stops that worker and frees its slot in the
  active tab limit. Reopening a name starts with empty state and new
  references. Never reuse references across broker connections. Restart
  the broker after 65,535 cumulative worker allocations.
- Input is newline-delimited JSON, limited to 256 KiB per frame including
  the newline. Both the MCP broker and Playwright bridge stop a worker if
  a reply exceeds 8 MiB, ends mid-frame or overflows the two-frame queue.
  Each broker tool call has a 70-second deadline. Notifications cannot
  invoke tools. There is no in-flight cancellation or concurrent dispatch.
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
