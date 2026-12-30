# Ask a human before a named click

Use [ReviewedTab](reviewed_tab.py) when several people or agents share
one host-controlled browser tab. The host configures the allowed actors,
exact page URL, button label and expected consequence. The caller can ask
for one named action. A trusted human must review the request before
dispatch. This helper is separate from [static readers](../cluster/),
which have no click tool.

The host must authenticate the actor, supply a unique action ID and own
the only route to the tab. Give agents access to the request operation
alone. Keep the raw SDK, approval callback, command line and MCP server
private. Only use a page the operator trusts. A named button can run
arbitrary page logic, including navigation and form submission.

Actor names, button slots and action IDs must match
`[a-z][a-z0-9_-]{0,31}`. Assign one ID per intended action and keep it
if the same request arrives again. A plain UUID may start with a digit.

## Host example

The host has already opened an approved page in `tab`. This example uses
a human-operated terminal. For a service, show the same fields in an
authenticated review interface separate from the agent.

```python
from uuid import uuid4
from integrations.workflows.reviewed_tab import Button, ReviewedTab, ApprovalError

def confirm(prompt):
    print("Requested by", prompt.actor, "action", prompt.action_id)
    print("Page", prompt.page, "revision", prompt.revision)
    print("Requested button", prompt.label, "slot", prompt.slot)
    print("Expected effect", prompt.consequence)
    return input("Type APPROVE to permit this one click > ") == "APPROVE"

review = ReviewedTab(
    tab,
    actors=["editor", "assistant"],
    buttons={"keep": Button("https://example.org/guide", "Keep", "Save the selected item")},
    ask_human=confirm,
    ttl_seconds=60,
)
# Generate and store this ID once when the host accepts a new request.
host_action_id = "a" + uuid4().hex[:31]
try:
    result = review.request(authenticated_actor, host_action_id, "keep")
except ApprovalError as error:
    print(str(error))
```

## What the checkpoint verifies

The helper requires one enabled button with an exact name. It checks the
current URL, reference and revision before and after the prompt. Only a
literal Python `True` authorizes the click. Approvals expire after 60 seconds
by default, with a maximum of 120. The host controls the prompt timeout.
An expired answer cannot trigger a click. Another request during review
gets `busy`. The final request uses the SDK's revision-pinned `click_once`.

The host must never attach a new tab or browser to an existing gate.
The helper remembers at most 1,024 IDs in memory. IDs are consumed when
review starts, including on refusal or failure. A restart discards that
record. If dispatch raises an error, the helper reports `unconfirmed`.
Inspect the outcome manually. Never automatically resubmit the click.
The label and expected effect describe host policy. The helper cannot
prove what a site's handler will do.

## Local tests

```sh
python -B integrations/workflows/test_reviewed_tab.py --dashdom target/release/dashdom
```

The live worker test uses a loopback counter, simulates a human decision
and verifies one click after a rejection, approval and duplicate request.
No public site or account participates.
