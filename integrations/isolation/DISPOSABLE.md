# Disposable MCP workers

Use `--disposable` when each agent request can finish in a single navigation
or workflow. Each call starts with fresh cookies, storage and page state.
JavaScript and workflow actions are available. Choose the ordinary broker
when the agent needs to inspect a page and act on it across several calls.

Run the local stdio broker from the repository root with a trusted binary.

```sh
python -B integrations/isolation/serve.py --dashdom target/release/dashdom --disposable
```

On Windows, use `target/release/dashdom.exe`. The agent connects over MCP
stdio. No browser service or public endpoint is required.

## Choosing a worker mode

| Broker mode | Worker lifetime | Tools and behavior |
| --- | --- | --- |
| Default | One worker per named tab | Retain page state for follow-up calls |
| `--disposable` | One worker per call | Navigate or run a workflow with the native JavaScript and action options |
| `--isolated-reads` | One Linux sandbox per call | Static public HTTPS navigation or CSS text extraction, without scripts or actions |

`--disposable` and `--isolated-reads` are mutually exclusive. Disposable
workers inherit the selected [worker configuration](README.md), including
its network policy and applicable resource budgets. A fresh process clears
local state between calls. It does not by itself confine filesystem access,
limit processor time, block scripts or prevent network side effects.

## What an agent can call

- `dashdom_navigate` loads one HTTP(S) page. JavaScript runs by default.
  Set `javascript` to `false` for static HTML. The native views and readiness
  settings remain available. Choose `view: "text"` for a compact result.
- `dashdom_workflow` loads the page, optionally fills named controls, clicks
  a named button, waits for readiness and extracts text by CSS selector.
  Put every step in the same call. See the [workflow contract](../../docs/SPEC.md#one-call-workflows)
  for the action and wait limits.

The worker exits before the broker returns the result. Treat any element
references, revisions or history identifiers in a snapshot as expired.
The optional `session_id` is validated as a label and discarded before
execution. Repeating a label or omitting it produces the same fresh start.
There are no retained tabs to close. The broker does not expose separate
click, fill, snapshot or session-close tools in this mode.

An operator can further narrow the catalog with
`--allow-tools dashdom_navigate` or `--allow-tools dashdom_workflow`.
The [tool policy](PERMISSIONS.md) applies to the whole method. Allowing
`dashdom_workflow` also permits its embedded actions.

## Example workflow

This example assumes an authorized search page with a textbox named
*Destination*, a *Search* button and a results list. The agent passes this
object as the parameters of one MCP `tools/call` request.

```json
{
  "name": "dashdom_workflow",
  "arguments": {
    "url": "https://example.org/search",
    "javascript": true,
    "fields": [{"name": "Destination", "value": "Kyoto"}],
    "submit": "Search",
    "wait_selector": "#results li",
    "selector": "#results li",
    "limit": 5
  }
}
```

## Failures and cleanup

Initialization launches a discovery worker, validates the two tools and
closes it. A permitted call starts a separate worker and checks its catalog
against the advertised tools before forwarding the arguments. A denied tool
or invalid session label never allocates a call worker. Startup and teardown
add latency to each permitted call.

The broker closes the worker on success, rejection, timeout or transport
failure. It never automatically repeats a workflow. A submitted form can
change remote state even if a later wait or extraction fails. If the reply
was lost, verify the outcome independently before considering a retry.

## Verification

Run the mock tests without starting workers or contacting any site.

```sh
python -B integrations/isolation/test_disposable.py -v
```

Supply a trusted local binary to include the native regression.

```sh
python -B integrations/isolation/test_disposable.py --dashdom target/debug/dashdom -v
```

The optional regression starts a loopback fixture and enables private
network access only on the test workers. It checks process cleanup,
independent cookies and storage, JavaScript settings and a single form POST.
