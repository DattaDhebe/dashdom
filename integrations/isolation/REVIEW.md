# Independent review scope

Status is **pending**. The included regression tests and platform reports
are project checks. No external reviewer has signed off on this release.

## Deployment being assessed

A trusted administrator runs one local stdio broker per trusted client.
The worker may process an untrusted document. The administrator selects
the executable, worker policy, allowed tools and optional destination
rules before startup. Capture the exact Git commit, executable digest,
OS, architecture, Python version, worker flags and host policy for a review.

| Component | Property to verify | Existing evidence |
| --- | --- | --- |
| Tool policy | One visible catalog, explicit denials, no argument values in decision logs | [Policy tests](test_permissions.py), [protocol tests](test_isolation.py) |
| Session lifetime | One worker per selected site or per disposable call, no retry after action loss | [Site tests](test_origins.py), [workflow tests](test_disposable.py) |
| Destination checks | Configured origins intersect with default network policy through redirects and subrequests | [Native policy](../../src/security.rs), [MCP tests](../../tests/mcp_stdio/cors.rs) |
| Linux | Restricted filesystem grants, filters, resource ceilings, process cleanup | [Launcher tests](test_linux_sandbox.py), [report](REPORT.md) |
| Windows | Job assignment precedes MCP input, process and CPU limits, cleanup after broker exit | [Worker tests](test_isolation.py), [CPU expiry](test_expiry.py) |
| macOS | File and CPU limits are applied before exec and verified in the child | [Launcher tests](test_macos_limits.py) |

Use loopback fixtures and synthetic records. Keep host credentials and
real page contents out of evidence. Report the observed result and any
material difference from the documented boundary. Link each change to a
regression test and record the independent retest date and disposition.

The [security policy](../../SECURITY.md) describes private reporting.
A review should distinguish application checks from operating system
restrictions and state any untested host or worker mode. Separate host
accounts and deployment controls remain necessary across trust boundaries.
