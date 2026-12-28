# DashDOM CDP previews

Use the [Playwright endpoint](PLAYWRIGHT.md) for isolated pages, navigation,
native locator reads and semantic actions through `chromium.connect_over_cdp`.
For a single read-only page, use the smaller endpoint below. The two
programs use different WebSocket paths, capabilities and script policies.

## Read-only page endpoint

This optional Python bridge exposes a **single page** over the Chrome DevTools
Protocol message format. Use a direct WebSocket client. It implements a small
subset of commands. This page endpoint does not implement Playwright's
`connectOverCDP` or Puppeteer. Browser discovery,
arbitrary script evaluation, screenshots, input and target management are
unsupported here. Use the [MCP client](../../examples/mcp-client/) for interaction.

## Start a local endpoint

Use Python 3.11+ in a virtual environment. From the repository root, install
the optional dependency and pass the path to a trusted DashDOM executable.
On Windows append `.exe` to the executable path.

```sh
python -m pip install -r integrations/cdp/requirements.txt
python integrations/cdp/bridge.py --dashdom target/debug/dashdom
```

The bridge prints a new `ws://127.0.0.1:<port>/devtools/page/<random>` URL.
Treat the entire URL as private. An application that has it can request a
public page and read the result. Do not publish it, forward the port or attach
an existing browser profile. The listener rejects browser origins, accepts
one client at a time and closes idle sessions after 120 seconds. Stop it with
Ctrl+C. Reconnecting starts with an empty page.

## Read a page

Send one JSON message per WebSocket text frame. The bridge accepts the
following sequence. Wait for each reply with its matching numeric ID.

```jsonl
{"id":1,"method":"Browser.getVersion"}
{"id":2,"method":"Page.enable"}
{"id":3,"method":"Page.navigate","params":{"url":"https://example.org/"}}
{"id":4,"method":"Runtime.evaluate","params":{"expression":"document.title","returnByValue":true}}
{"id":5,"method":"Runtime.evaluate","params":{"expression":"document.body.innerText","returnByValue":true}}
```

Each navigation invokes `dashdom navigate URL --no-js` with its default
network restrictions. The bridge does not share cookies or browser state
between loads. A successful navigation returns a frame ID and loader ID.
When `Page.enable` is active, a `Page.loadEventFired` message follows that
reply. On failure, check `result.errorText` before reading. The previous
successful snapshot remains available.

Despite the wire method name, `Runtime.evaluate` only looks up four exact
strings in the snapshot. It accepts `document.title` (up to 512 characters),
`document.body.innerText` (up to 4,000 characters of normalized body text),
`document.URL` and `location.href` (the same redacted URL). Page text can
contain personal information. The bridge does not execute expression strings.
It rejects unsupported methods and parameters with protocol errors.

## Comparing engines and reading a single page

The [compatibility runner](../../benchmarks/compat/) uses Playwright to
control separate Chrome, Edge and Firefox processes. For its reference
read it navigates a page, selects elements by CSS and reads their text.
The DashDOM adapter for that same test uses the native CLI. This checks the
two implementations against common expectations. It does not connect
Playwright to this WebSocket endpoint. In particular, a Playwright client
cannot create contexts or pages, run locators, wait for events or perform
actions through this bridge. The runner's `--lightpanda-cdp` option is only
for a separately running Lightpanda instance.

For an application that needs only these read operations, use a WebSocket
client directly. This Python example omits `Page.enable` so no event
messages interleave with replies.

```python
import asyncio
import json
from getpass import getpass
from websockets.asyncio.client import connect

async def read_title(endpoint):
    async with connect(endpoint, proxy=None) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Page.navigate",
                                  "params": {"url": "https://example.org/"}}))
        page = json.loads(await ws.recv())
        if "loaderId" not in page.get("result", {}):
            raise RuntimeError("Page navigation failed")
        await ws.send(json.dumps({"id": 2, "method": "Runtime.evaluate",
                                  "params": {"expression": "document.title"}}))
        return json.loads(await ws.recv())["result"]["result"]["value"]

print(asyncio.run(read_title(getpass("Paste the local endpoint and press Enter "))))
```

## Check locally

```sh
python -B integrations/cdp/test_bridge.py --dashdom target/debug/dashdom -v
```

The tests use real WebSocket connections, an in-memory page loader for
successful reads and the actual DashDOM executable for the private network
rejection check. They make no public web requests.
