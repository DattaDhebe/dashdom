# Local HTTP bridge for DashDOM

Use this optional, stateless adapter when an agent can send HTTP requests
but cannot speak stdio MCP. It needs Python 3.11+ and a trusted native
DashDOM build. The overview, Markdown and idle options require a build
from this checkout. The bridge runs one fresh browser process per read.

## Start locally

Set `DASHDOM_API_TOKEN` to a fresh random value of 32–256 visible ASCII
characters without spaces. Use a local secret manager or generate it in
the environment of the processes you intend to authorize. In PowerShell
you can run the following from the repository root.

```powershell
$env:DASHDOM_API_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
python integrations/local-api/server.py --binary .\target\release\dashdom.exe
```

On macOS or Linux with Bash and a current DashDOM executable on PATH use

```bash
export DASHDOM_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
python3 integrations/local-api/server.py
```

Give the client the **same** token using its own environment. Do not save
the token in the repository, command arguments or a URL. Only trusted local
clients should have it. Restart the bridge with a new token to rotate it.

## Read a public page

Send JSON with `POST /v1/read` and `Authorization: Bearer <token>`. This
example uses Python's standard library and connects directly to loopback.

```python
import http.client
import json
import os

client = http.client.HTTPConnection("127.0.0.1", 8797, timeout=50)
client.request("POST", "/v1/read", json.dumps({
    "url": "https://example.org/",
    "format": "overview",
    "idle_ms": 250,
}), headers={
    "Authorization": "Bearer " + os.environ["DASHDOM_API_TOKEN"],
    "Content-Type": "application/json",
})
response = client.getresponse()
print(response.status, response.read().decode())
client.close()
```

| Field | Accepted values |
| --- | --- |
| `url` | Required HTTP(S) URL up to 4,096 UTF-8 bytes without user information |
| `format` | `json` (default snapshot), `overview` (JSON) or `markdown` (raw text) |
| `idle_ms` | Optional integer from 1 through 5,000, with a 10-second readiness timeout |
| `no_js` | Boolean, default `false`. Set to `true` to skip page scripts |

The bridge binds only to `127.0.0.1` on port 8797 or the supplied `--port`.
It requires the matching IP and port in `Host` and rejects requests carrying
browser origin, referrer or Fetch Metadata headers. Do not expose this HTTP
server through a public interface, tunnel or reverse proxy. DashDOM keeps its
default public-network restrictions. Treat returned page content as untrusted.

Provide a `Content-Length` and at most 8 KiB of JSON. There are four
concurrent request slots and a 45-second process timeout. Status codes
include 401 for invalid credentials, 403 for rejected hosts or browser
requests, 413 for an oversized body, 502 for a failed read, 503 when busy
and 504 on timeout. Access logging and CLI error output are disabled.
The page URL is visible in the local browser process arguments. Avoid
URLs containing private data.

Run `python -B integrations/local-api/test_server.py -v` for offline tests.
