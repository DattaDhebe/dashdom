# Read a JavaScript result with Hermes Agent or LangChain

This opt-in example runs one local DashDOM process per call. The operator
chooses a trusted executable and **one public HTTPS page**. The model can
request a CSS selector or ask for a graphical handoff. The tool returns
one bounded value, with no model API, remote browser or automatic fallback.
Use a local host and disable remote tracing to keep results local. A host
configured with a cloud model can send tool output to that model.

The [Hermes package](hermes-dashdom/) is a community example for review.
It uses the [Python SDK](https://github.com/NousResearch/hermes-agent/blob/6302a3eeb4da5ae5b5548f9dc3908cc790e50752/apps/docs/content/en/developer-guide/plugins/sdk-guide.md).
It has no catalog listing or upstream endorsement.

## Verify the result first

Install [DashDOM v2.1.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1)
and Python 3.11+. Set the variables in the process running the adapter.
Use an absolute path to the native executable, including `.exe` on Windows.
Only use an approved, read-only page with no private data in its URL.
The hostname must be public, with a path and default HTTPS port.

```sh
export DASHDOM_BINARY=/absolute/path/to/dashdom
export DASHDOM_PAGE='https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free'
python integrations/frameworks/hermes-dashdom/scripted.py --selector '#result'
```

In PowerShell set the variables as follows, then run the same Python command.

```powershell
$env:DASHDOM_BINARY = (Get-Command dashdom.exe).Source
$env:DASHDOM_PAGE = 'https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free'
```

The query selects two train filters. The initial HTML says `Loading timetable…`.
The page module computes the first departure matching both. Expected response
after JSON decoding follows.

```json
{"status":"ok","untrusted_text":"G24 · 08:15 → 08:45 · Platform 3"}
```

## Hermes Agent

Use a Hermes installation that provides `hermes_sdk.Plugin` and
`hermes plugins manifest`. The PyPI `hermes-agent==0.19.0` wheel inspected
for this example lacks this SDK. Use an [upstream installation](https://github.com/NousResearch/hermes-agent)
that includes the SDK. Run the checks from a trusted checkout with the
environment above. They import the plugin.

```sh
hermes plugins manifest ./integrations/frameworks/hermes-dashdom --check
hermes plugins validate ./integrations/frameworks/hermes-dashdom --require-sdk
```

Use a fresh local profile. Copy the `hermes-dashdom` directory into
the profile's `plugins` directory. By default the resulting file is
`~/.hermes/plugins/hermes-dashdom/plugin.yaml`. Keep the adjacent Python
files. Follow the [Hermes plugin guide](https://github.com/NousResearch/hermes-agent/blob/6302a3eeb4da5ae5b5548f9dc3908cc790e50752/apps/docs/content/en/user-guide/features/plugins.md)
for profile selection. Confirm the executable and page are visible to the
plugin process, then enable this plugin in the same profile.

```sh
hermes plugins enable hermes-dashdom
hermes plugins show hermes-dashdom
```

Start a new session and request `dashdom_extract_value` with
`{"selector":"#result"}`. The expected answer is the departure above.
Disable the plugin with `hermes plugins disable hermes-dashdom`. Close
the session and clear the two environment variables when done.

## LangChain Core

The [static tool](dashdom_adapters.py) remains available. To opt in to
scripts, install `langchain-core==1.9.8` in an isolated Python environment
and copy [scripted.py](hermes-dashdom/scripted.py) beside this code.
This invocation does not require Hermes or a model.

```python
import os
from scripted import langchain_scripted_tool

tool = langchain_scripted_tool(
    binary=os.environ["DASHDOM_BINARY"], url=os.environ["DASHDOM_PAGE"]
)
result = tool.invoke({"selector": "#result"})
if "error" in result:
    raise RuntimeError(result["error"])
print(result["untrusted_text"])
```

## Boundaries and cleanup

- The crawler honors robots.txt, limits scripts to anonymous same-origin
  GETs, allows up to eight script subrequests and visits one document.
  The selector must match exactly one element after a 300 ms quiet interval.
  Results longer than 1,000 characters are rejected. A quiet interval
  cannot guarantee all future timers have run. Use a selector that identifies
  the ready state. Treat returned text as untrusted data.
- The adapter returns a short `error` for missing configuration, invalid
  input, reported script failures, incomplete reads or timeout. It waits
  at most 30 seconds for the local child, then kills and reaps it. Every
  call starts fresh. No retries, persistent account, form actions or
  cross-origin exceptions are configured.
- When a screenshot, layout or visual verification is needed, pass
  `{"selector":"#result","graphical":true}` to request a handoff.
  The agent cannot open a user's browser. The operator may independently
  run `python integrations/frameworks/hermes-dashdom/scripted.py --graphical`
  to open the configured URL in the system's default browser. This uses
  that browser's profile, cookies and network policy. Only do this if
  separately approved. Close the tab manually. No result is sent back.

## Replay and evidence

From the repository root, replay the public page's checked-in files with
the same executable. No model, cloud provider or public server is needed.

```sh
python -B integrations/frameworks/test_scripted.py --dashdom "$DASHDOM_BINARY"
python -B integrations/frameworks/test_scripted.py --dashdom "$DASHDOM_BINARY" --hermes --langchain
```

The first command checks the shared reader and skips unavailable host tests.
The second requires both real libraries in the active interpreter. Use
one flag at a time for separate environments. The fixture serves the
train HTML and JavaScript on loopback. Only the harness replaces the
public origin with this fixture and grants the native process loopback access.

With a current development executable, add `--development` to either
command. The additional cases return HTTP 404 to a dedicated worker and
an EventSource. Even though the page handles each error and leaves a
matching element in place, the tool must return `script_failed`.
The v2.1.1 crawler can miss those failures. Its checks below cover an
exception thrown directly by the page.

On Windows x64 with Python 3.13.11 and DashDOM v2.1.1 all five tests passed.

| Evidence | Coverage |
| --- | --- |
| [Hermes revision 6302a3e](https://github.com/NousResearch/hermes-agent/tree/6302a3eeb4da5ae5b5548f9dc3908cc790e50752) with SDK 0.1.0-beta | Real in-process plugin registration, argument validation and dispatch in a disposable profile. The upstream SDK-required validator passed all 16 checks. No chat, gateway or isolated plugin-host run. |
| LangChain Core 1.9.8 | Real `StructuredTool.invoke`, including rejection of model-supplied URLs. |
| Local executable | Both hosts extracted the train and rejected a throwing script. The standalone CLI helper also returned G24 from the public page. |
| Simulations | A mocked timeout and graphical launch. The test never opens the user's browser. |

For upstream review, the adapter's entry point is
[the SDK tool declaration](hermes-dashdom/__init__.py) and the
[manifest](hermes-dashdom/plugin.yaml) declares its configuration.
The [host tests](test_scripted.py) use the pinned host's Python registration
APIs to avoid a model call. Those test APIs may change independently of
the public SDK.
