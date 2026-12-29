# Local MCP tool permissions

[ToolPolicy](permissions.py) filters a local broker's MCP tool catalog and
checks each requested tool name. An administrator supplies one policy per
serial broker connection. No caller identity, prompt, role or tool annotation
grants access.

## Choosing tools

Use `--allow-tools` on the broker command line to select the tools for one
client connection. Add `--audit-tools` to write permission decisions to
standard error. Both options are off by default.

```sh
python -B integrations/isolation/serve.py --dashdom target/release/dashdom \
  --allow-tools dashdom_navigate,dashdom_text,dashdom_close_session --audit-tools
```

The example allows page navigation with the normal script settings. It
does not enforce read-only requests. Use the [isolated reader](README.md#isolated-reads-on-linux)
for a fresh Linux worker with page scripts disabled. Its catalog can only
be narrowed further. A client that cannot close sessions may exhaust its
tab capacity until the connection ends.

Omitting the allowlist preserves the complete catalog available in the
selected worker mode, including future tools. An explicit list admits only
the exact names listed. A new tool in a later release stays hidden until
the administrator includes it.

```python
from permissions import ToolPolicy

policy = ToolPolicy("dashdom_navigate,dashdom_text,dashdom_close_session")
visible = policy.bind(worker.tools)
assert policy.allows("dashdom_text")
assert not policy.allows("dashdom_click")
```

Use one comma-separated string with 1 to 64 distinct names. Each name is
at most 64 ASCII characters. It starts with `dashdom_` and a lowercase
letter, then uses lowercase letters, digits and single underscores between
words. Empty strings, extra commas, whitespace, wildcards, duplicate names
and case changes are invalid. Only Python `None` selects the default.

Tool permissions cover whole MCP methods. For example, `dashdom_navigate`
can execute page scripts and initiate requests. A permitted
`dashdom_workflow` can perform actions embedded in its arguments, including
actions whose standalone methods were omitted. The allowlist does not
restrict arguments, network destinations, scripts or side effects within an
allowed tool. Keep the broker's existing [worker restrictions](README.md)
and argument checks. Use the isolated static reader for its narrower
contract when appropriate.

Include `dashdom_close_session` explicitly if an agent needs to release
named tabs. Omitting it can leave tabs occupying the broker's capacity until
disconnect. The broker must still close all workers on shutdown.

## Broker integration

1. Construct `ToolPolicy(allow=None, *, audit=False, stream=None)` from trusted
   local configuration before startup. Report malformed configuration as a
   startup error. Keep the policy outside MCP request parameters.
2. During initialization, obtain the normal catalog or the existing
   mode-specific subset, such as `read_catalog(worker)`. Call
   `policy.bind(catalog)` while initialization cleanup still owns the discovery
   worker. Retain the returned entries for `tools/list`. Binding preserves
   worker order and schemas. A missing or ambiguous configured name raises
   `ValueError`. Abort initialization and release the discovery worker on
   failure. A successfully bound instance cannot be rebound.
3. For each valid `tools/call` envelope, call
   `policy.allows(params.get("name"))` once. Deny a false result with a fixed
   protocol error before looking up a session, reserving a tab, creating a
   worker or handling broker-local tools. The helper denies calls before
   binding. Pass only the tool name to this gate.
4. Retain the original argument validation, worker mode checks, tab limits
   and execution path for allowed names. An allowed decision says nothing
   about argument validity or execution success.

Discovery may require launching a worker during initialization so that
the broker can validate the names against that actual binary. A denied
call must never create another worker or consume an existing spare.

## Optional decision audit

Set `audit=True` for JSON Lines on standard error, or also supply
`stream=` with a trusted text sink. Reserve standard output for MCP traffic.
An approved tool name appears only when explicitly configured and present
in the bound catalog. Denials and decisions under the default full catalog
omit the name.

```jsonl
{"event":"tools/call","decision":"allow","tool":"dashdom_text"}
{"event":"tools/call","decision":"deny"}
```

Records contain no arguments, URLs, session or caller identifiers, prompts,
outputs or unrecognized names. Each instance emits at most 1,024 records of
up to 128 ASCII characters each, including the newline. Logging stops at the
cap or on a stream error. Decisions continue unchanged. Writes are synchronous,
so arrange for the consumer to drain the stream. This diagnostic log cannot
confirm execution or provide a complete history.

## Offline tests

From the repository root, run the following command. The tests use local
catalogs, in-memory streams and a mock worker factory.

```sh
python -B integrations/isolation/test_permissions.py -v
```
