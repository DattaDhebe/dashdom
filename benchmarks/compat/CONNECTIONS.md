# Check HTTP/1.1 connection reuse

Use Python 3.11 or later and a local DashDOM binary supporting
`--allow-origin`. Append `.exe` on Windows.

```sh
python -B benchmarks/compat/connections.py --dashdom target/release/dashdom
```

[Network::client_for](../../src/network.rs) caches a client for each
scheme, host and port within one network instance. It configures
`pool_max_idle_per_host(2)`. This limits idle sockets. Active fetches can
use more. [Named MCP sessions](../../src/mcp.rs) have separate browser
instances and `dashdom_close_session` drops the selected session.

The check runs one MCP process against one permitted loopback origin.
Each HTTP/1.1 socket gets a distinct ID when the server accepts it.

1. The first navigation and five further visits must use one connection.
2. A second private session must receive its own connection and cookie.
3. Four scripted fetches in the first session wait behind a server
   barrier. After all responses, one or two idle sockets must remain.
   The next navigation must reuse one.
4. Closing the first session must release its sockets while the second
   session reuses its existing socket and cookie. Reopening the first ID
   starts without cookies on a new connection.

Success requires 15 verified GETs and client EOF on all six connections
before MCP shutdown. The check times out after 30 seconds with separate
bounded cleanup. First and median warm navigation times include local
MCP exchanges. Treat them as diagnostics. This fixture covers neither
TLS, HTTP/2 nor DNS refresh.
