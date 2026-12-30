# Record and replay static reads

For an interactive tab, use a separate [human approval checkpoint](APPROVALS.md).
The static plans below cannot include actions.

Use [read_workflow.py](read_workflow.py) with Python 3.11+ and the
[v1.7 development SDK](../clients/#one-page-reads). Copy the helper beside
your application. Use the installed wheel or place the source `dashdom.py`
beside it and pass a trusted executable path as `binary=`.

The host chooses fixed URLs, approved origins and optional named selectors
and search phrases. Give the model only `workflow.schema()`. Choose public,
non-sensitive aliases because they appear in both the schema and the saved
plan. Every slot can use any configured selector or query.

```python
import json
from read_workflow import ReadWorkflow

workflow = ReadWorkflow(
    {"guide": "https://example.org/"},
    allow_origins=["https://example.org"],
    selectors={"heading": "h1"},
    queries={"subject": "Example"},
)
request = '{"version":1,"steps":[{"id":1,"slot":"guide","selector":"heading","query":"subject"}]}'
check = workflow.validate(request)
if check["ok"]:
    saved = workflow.record(request)
    # Review and authorize the plan before invoking the reader.
    result = json.loads(workflow.replay(saved))
    if result["ok"]:
        print(result["results"][0]["data"]["title"])
    else:
        print(result["error"])
else:
    print(check["error"])
```

## What the host can save

`record` validates and returns canonical JSON with explicit defaults. It
performs no reads or file writes. Invalid input raises `PlanError` with
the same `diagnostic` object returned by `validate`. Keep the host bindings
private and stable across replays. Changing a binding changes what an
existing plan reads. The plan contains no page data, URLs, raw selector
or query values, credentials or launch settings.

`replay` validates the entire plan again and returns a separate JSON string.
Successful results contain **untrusted page data and source URLs**. Avoid
logging them. Each step starts a fresh static reader, so replays can return
different content. No scripts, shared sessions, action tools, old browser
references or retries are supported. A failed read stops the run and
discards earlier results. Failure output contains a fixed code and, when
applicable, the one-based step position. Earlier requests may have completed.

## Bounds

- Supply UTF-8 JSON bytes or a string up to 8 KiB. Use 1–8 steps with
  distinct integer IDs from 1 to 65,535. The runtime checks duplicate keys,
  unique IDs and query lengths in addition to the generated schema.
- Bind 1–64 resources and origins. Each optional alias map holds up to 64
  entries. Aliases start with a lowercase ASCII letter and use at most
  32 lowercase letters, digits, underscores or hyphens. HTTPS is required
  and private network access is disabled by default. Native origin rules
  also apply to redirects and allow any path within an approved origin.
- `page` is the default format and accepts `selector`, `query` and a limit
  of 1–4,000 characters. `article` and `table` accept 1–20 blocks or rows.
  Only tables accept `index` from 0 to 31. All formats allow `offset` from
  0 to 100,000. Check each result's `limited` and `next_offset`.
- The compact UTF-8 reply budget defaults to 65,536 bytes including the
  JSON envelope. Set `max_response_bytes` from 256 to 262,144 on the host.
  The check runs after each read and does not bound network traffic or total
  run time. The SDK applies its own deadlines to each request.

Run `python -B integrations/workflows/test_workflow.py` from the repository
root for offline checks. Append the path to a matching native executable
to exercise two loopback origins and verify redirect policy.
