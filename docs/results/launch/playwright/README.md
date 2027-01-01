# Open shadow controls in the development bridge

1 January 2027 · Windows 11 x64 build 26300 · Python 3.13.11 · Playwright 1.66.1.
Worker and adapter changes are in `75edc50`. The worker reports 2.1.1
because the branch has no release. Identify it by its SHA-256 in each file.

| Worker and bridge | Locked operations | Separate component fixture |
| --- | ---: | ---: |
| [Windows ZIP v2.1.1](../../release-windows/v2.1.1/playwright.json) | 116/117 | [4/20](release.json) |
| [Starting source 86a9d63](../../mixed-tabs/playwright.json) | 116/117 | [4/20](before.json) |
| [Development](playwright.json) | 116/117 | [20/20](after.json) |
| Development, fresh ZIP consumer | Untested | [20/20](consumer.json) |
| Chrome for Testing 159.0.8154.112 | [117/117](../../playwright/chromium.json) | [20/20](chrome.json) |

A [second development build](../verification/) repeated the 116/117
matrix and 20/20 ZIP consumer results after the diagnostic changes.
The [dynamic import build](../imports/) repeated both results. The v2.1.1 component check uses the released executable with the bridge
from its tagged sources and the same 20-observation client harness.

Each cell requires both stock clients. The [fixture](../../../../integrations/cdp/matrix/shadow.html)
loads declarative and script-created roots, resolves duplicate field IDs,
types, checks button state, clicks and reads a changed receipt. It tests
union ordering, host text, XPath scope, detached elements and typing with
1,005 extra nodes. Closed and hidden cases check boundaries. Nineteen
expectations are common. Chrome returns `sample` for `data-note`, while
DashDOM withholds it. A client error is a failed check.

## Why 116

The fixed [read.all operation](../../../../integrations/cdp/matrix/elements.py)
enumerates three stops and reads `data-code` from each. Both clients report
a client error because the worker rejects the protected name. The new
enumeration case reads ordinary titles in order. It establishes that
enumeration works without granting custom data access. We kept the
[original manifest](../../../../integrations/cdp/matrix/v1.tsv), numerator and
attribute policy. The other 116 operations include navigation, load waits,
forms, popups and extraction. This leaves visual hit testing, cross-root
tab order, general callbacks and additional frame behavior open.

The [v1.0.0 clients](legacy.json) verified 22 schemas and 11 loopback requests.
[URL checks](url.json) passed 987 cases. These are separate denominators.

## Reproduce

Use Python 3.11+, Node and the [matching source checkout](../../../../integrations/cdp/PLAYWRIGHT.md).
Use a fresh output directory. These commands assume a POSIX shell and
a locally built worker. Append `.exe` on Windows. Use the new fixture with
the original bridge and worker from `86a9d63` to reproduce the earlier row.

```sh
cargo build --locked --release
python -m pip install -r integrations/cdp/requirements.txt playwright==1.66.1
npm install --prefix target/playwright-matrix --ignore-scripts --no-save --no-package-lock @playwright/test@1.66.1
export DASHDOM_PLAYWRIGHT_TEST="$PWD/target/playwright-matrix/node_modules/@playwright/test"
python -B integrations/cdp/matrix/run.py target/release/dashdom --baseline docs/results/playwright/dashdom.json
python -B integrations/cdp/test_shadow.py --dashdom target/release/dashdom
python -B integrations/cdp/test_shadow.py --chrome "$CHROME"
python -B integrations/cdp/test_shadow.py --replay
```

## Package for a clean consumer

Generate notices for the exact target after building. The Windows GNU
check used PowerShell and a fresh dependency directory. The script builds
a ZIP, verifies every member after extraction and runs both clients from a
temporary project. Playwright supplies a compatible Node runtime and
playwright-core for the 20 observations. The package contains no Chrome.
Use `--dependencies DIR` for dependencies installed with `pip --target DIR`
or use a fresh virtual environment.

```powershell
.\scripts\notices.ps1 -Target x86_64-pc-windows-gnu -OutputPath "$PWD\target\worker-notices.txt"
python -B scripts/pack_playwright.py --worker target/release/dashdom.exe --notices target/worker-notices.txt --out target/bridge-zip
Get-FileHash target/bridge-zip/dashdom-playwright.zip
Get-Content target/bridge-zip/SHA256SUMS
```

Match this checksum against the trusted packager's copy before unpacking.
After extraction, install `requirements.txt` in the consumer environment
and follow `README.txt`. On POSIX restore executable permission with
`chmod +x dashdom`. Keep the endpoint private. The ZIP is for local
development. Its clean-consumer test covers native workers and trusted
loopback pages. It makes no claim about published package availability.
