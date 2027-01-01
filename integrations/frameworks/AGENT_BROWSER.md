# agent-browser compatibility check

The [documented CDP option](https://github.com/vercel-labs/agent-browser/blob/main/docs/content/docs/cdp-mode.mdx)
can connect the native agent-browser CLI to DashDOM's local
[development bridge](../cdp/PLAYWRIGHT.md). This is an experimental
third-party client check. There is no native DashDOM engine selection
in the client. The bridge after v2.1.1 adds page discovery and load events
for explicitly attached sessions. The v2.1.1 bridge alone lacks these changes.

## Reproduce locally

Use Python 3.11+, a trusted native DashDOM v2.1.1 executable and the native
agent-browser 0.45.1 executable. For a local npm install, the platform
executable is under `node_modules/@agent-browser/cli-<platform>/bin/`.
On Windows x64 its name is `cli-win32-x64-msvc/bin/agent-browser.exe`.
Use a fresh environment. No Chrome download, provider or model is required.

```sh
python -m pip install -r integrations/cdp/requirements.txt
npm install --prefix ./target/agent-browser --ignore-scripts --no-audit --no-fund agent-browser@0.45.1
python -B integrations/frameworks/test_agent_browser.py --agent-browser /absolute/path/to/agent-browser --dashdom /absolute/path/to/dashdom
```

The [probe](test_agent_browser.py) uses the documented
`--session NAME --json --cdp WS_URL open URL` command, then reuses that
isolated session. It supplies a temporary home and socket directory,
starts a loopback page fixture and closes the client in a `finally` block.
The WS address grants control of the bridge. Keep it local and out of logs.
The probe checks that the fixture receives only the initial and reload GETs.

## Observed on Windows x64

The real CLI ran against [the board](../cdp/matrix/board.html) using Python
3.13.11, websockets 15.0.1 and the local v2.1.1 worker. The table covers
the ten commands tested, with seven successful operations.

| Command | Result |
| --- | --- |
| `--cdp WS_URL open URL` | Correct board URL and title |
| `get title` | Departures · G24 |
| `get url` | Exact board URL |
| `eval document.body.innerText` | Bounded body text included Kyoto, Osaka and Nara |
| `tab list` | One active tab with the board URL. The tab metadata title was empty. |
| `reload` | A second GET of the same URL |
| `close` | Session closed |
| `get text h1` | Unsupported selector helper in `Runtime.evaluate` |
| `get count .stop` | Unsupported selector helper in `Runtime.evaluate` |
| `snapshot -i` | Unsupported `DOM.enable` |

The accepted expression maps to an existing bounded document read.
Arbitrary evaluation remains disabled. No conclusion about screenshots,
actions or untested commands follows from these results.
