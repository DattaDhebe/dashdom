# Restrict browser destinations

A trusted operator sets these options at launch. A page or MCP request
cannot add destinations. Use the worker and launcher from the same source
revision. An older worker that does not recognize `--allow-origin` exits
before the broker can complete its handshake.

## One list for every worker

Repeat `--allow-origin` to allow more than one origin. The same option
works on the native CLI for navigation, MCP and crawling.

```sh
dashdom --allow-origin https://docs.example.com mcp

python -B integrations/isolation/serve.py --dashdom target/release/dashdom \
  --disposable --allow-origin https://docs.example.com \
  --allow-origin https://static.example.com
```

An origin consists of scheme, host and effective port. A trailing slash
is optional. Host comparisons use the native URL parser. The default
HTTPS port is 443, so `https://docs.example.com:443` matches the first
example. HTTP, subdomains and non-default ports each need their own entry.
Credentials, paths, wildcard hosts, queries and fragments are invalid.
Omitting the option preserves the standard destination policy.

The native executable accepts up to 64 origins of at most 2,048 bytes.
The broker accepts up to 64 of at most 1,024 UTF-8 bytes each, with a
16 KiB limit on the combined origin arguments. It checks syntax and size
before launch. The worker applies its URL and network policy at startup.

Every request must also satisfy DashDOM's private-network restrictions,
address checks, content policy, same-origin or CORS requirements and any
additional worker restrictions. A redirect to an unlisted destination
fails before the next request. A crawl remains confined to the seed origin.
An origin rule applies to all paths and permitted methods at that origin.
It cannot restrict requests to one account or turn a workflow into a
read-only operation.

## One origin per persistent tab

```sh
python -B integrations/isolation/serve.py --dashdom target/release/dashdom \
  --site docs=https://docs.example.com --site help=https://help.example.com \
  --max-tabs 2 --allow-tools dashdom_navigate,dashdom_text,dashdom_close_session
```

A client selects the `docs` worker with this MCP tool call.

```json
{
  "name": "dashdom_navigate",
  "arguments": {"session_id": "docs", "url": "https://docs.example.com/start"}
}
```

The broker discovers tools in a restricted worker, closes it, then creates
a new worker on first use of each named tab. Closing a tab discards its
worker. Reopening it uses the same restriction. The broker accepts 1 to
32 distinct names, each containing 1 to 128 ASCII letters, digits, dots,
underscores or hyphens. An omitted label selects `default`, which must
be explicitly configured. Unknown labels fail before worker creation.
`--max-tabs` controls how many workers may be live at once.

`--site` is incompatible with `--allow-origin`, `--isolated-reads` and
`--disposable`. Both destination options require native workers. Use a
separate broker for each trusted client. Session names select a worker
and provide no authentication. These checks constrain the engine's HTTP
requests. Use host-level network controls for OS-wide restrictions.

## Verify locally

```sh
python -B integrations/isolation/test_origins.py --dashdom target/release/dashdom -v
```

The regression uses two loopback servers with different ports. It checks
the exact requests received, including a blocked redirect. Only this local
fixture enables private networking.
