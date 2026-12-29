# Reporting a security issue

Use [GitHub’s private vulnerability reporting form](https://github.com/DattaDhebe/dashdom/security/advisories/new)
if it is available. Otherwise ask the maintainer for a private reporting
channel in a public issue without sharing sensitive details. Keep private
pages, credentials, storage, cookies and personal information out of reports.

Include the version or commit, operating system, enabled flags, expected
behavior and observed impact. Use a minimal local page with fictional
data. Avoid testing on third-party systems.

The maintainer can confirm the affected versions privately, isolate a
regression test, review the fix on the supported platforms and coordinate
a release and advisory with the reporter. A fix on the source branch can
precede updates to packages. Check the version of the executable you run.

## Deployment boundaries

Use a fresh process per trust boundary. Treat page output as untrusted.
Keep private networking and cross-origin modules off unless required for
a trusted task. Isolate sensitive networks at the operating-system level.
Do not put credentials or private profile directories in a shared runtime.

DashDOM embeds QuickJS and parses untrusted input in process. Its turn,
heap and request budgets do not provide OS isolation. The optional
[Linux limits](integrations/limits/) can constrain CPU time, address
space and wall time. Use an unprivileged account and operating-system
isolation for untrusted pages. Local HTTP and CDP endpoints must stay on
loopback. Treat their connection details as private.

The optional broker offers [isolated MCP workers](integrations/isolation/)
and a [Playwright process per page](integrations/cdp/PLAYWRIGHT.md).
Each native worker starts with a minimal environment, a new temporary
working directory and independent browser memory. It retains the host
account's filesystem and OS permissions. The ordinary `dashdom mcp`
command still uses a single process.

Run one broker per trusted client. Session labels select workers and
cannot authenticate a caller. Restrict tools through the [broker catalog](integrations/isolation/PERMISSIONS.md)
and assign [allowed origins](integrations/isolation/ORIGINS.md) at startup.
A tool decision does not inspect the effect of a page script or authorize
specific form values. Require human review for sensitive workflows. Use
[disposable calls](integrations/isolation/DISPOSABLE.md) when state should
expire after one operation. Closing the browser cannot undo a submission.

The [worker report](integrations/isolation/REPORT.md) checks requested limits
locally. On macOS, `--macos-limits` limits CPU, descriptors, file growth
and core dumps. File reads and network access still use the host account.
There is no macOS process memory limit in this mode.

On Windows, `--windows-job` assigns the worker to a
[Job Object](integrations/isolation/#native-windows-jobs) before MCP
initialization. The job limits processes, memory and CPU time and ends the
worker when the broker closes its handle. The broker verifies the assigned
limits before forwarding requests. A failed check stops the worker.
A job retains the host account's access to files and the network.

On supported Linux x64 and ARM64 hosts, `--linux-sandbox` starts workers under
[Landlock and seccomp](integrations/isolation/#native-linux-sandbox).
The launcher restricts filesystem operations and process creation,
limits CPU and virtual memory and fails startup if confinement fails.
It shares the host network and kernel. See the
[architecture and deployment modes](docs/ARCHITECTURE.md) before using
the broker to process untrusted documents.

The source build's global `--https-only` flag rejects HTTP even on
redirects. It preserves the default private-address restrictions.
For one-off static reads, the Linux
[isolated reader](integrations/isolation/#isolated-reads-on-linux)
starts a separate worker per call, disables JavaScript and limits outbound
TCP connections to port 443. This leaves DNS, UDP and host-level network
access controls to the deployment. Use separate deployments for unrelated
tenants.

For stronger separation, the optional Linux container runs with a read-only
root filesystem, no host mounts or capabilities, CPU and memory quotas and
networking disabled by default. The broker inspects the stopped container
before starting it by ID and rejects unexpected mounts or missing limits.
Image health checks and Docker logging are disabled for these workers.
Enabling `--public-network` selects Docker
bridge networking. Enforce outbound restrictions on the host as well.
Keep the Docker daemon and socket private. Containers share the host kernel.

Cookies remain in memory. The engine applies host-only storage, Secure
and HttpOnly checks, explicit root paths for host-prefixed cookies, and
secure origin requirements for protected prefixes. It rejects unsupported
partitioned cookies. DashDOM enforces a
[subset of content security policy](docs/SPEC.md#document-content-policy).
Full SameSite semantics, cross-origin frames, site isolation within a tab and a complete
browser sandbox remain outside the implementation. See the [limits](docs/SPEC.md) and
[preference storage policy](docs/PROFILES.md).
