# Script recovery on Windows x64

DashDOM passed **1 of 5** checks with `--recover-scripts` in
[v2.0.0](v2.0.0.json) and **5 of 5** in [v2.0.1](v2.0.1.json).
Both versions passed all five strict controls with recovery disabled.
Three controls require a JavaScript error and no extracted text.

| Case | Strict result | v2.0.0 recovery | v2.0.1 recovery | Expected text | Exceptions | Failed sources |
| --- | --- | --- | --- | --- | ---: | ---: |
| Healthy page | Read | `pass` | `pass` | `Ready` | 0 | 0 |
| Later readiness listeners | JS error | `read_failed` | `pass` | `once interactive ready complete property loaded` | 3 | 0 |
| Independent module after HTTP 404 | JS error | `read_failed` | `pass` | `Wait independent` | 0 | 1 |
| Throwing classic and delayed window load | JS error | `read_failed` | `pass` | `Chunk script loaded` | 2 | 0 |
| Missing classic and fallback | Read | `diagnostics` | `pass` | `Fallback loaded` | 0 | 1 |

Each check starts with `Wait` in the same document. A recovery pass requires the
expected text, the exact counters above, zero blocked sources and the expected
loopback requests. A `read_failed` result means the scripted read failed or did
not initialize. The `diagnostics` result means the fallback text matched but
the counters did not. The reports store verdicts. Expected text and counters
come from the [fixtures](../../../benchmarks/compat/recovery.py).

Only the v2.0.1 run included the five reference browsers. All five matched
the static and scripted text on every fixture. The browser versions reported
by Playwright were Chrome for Testing 159.0.8154.112, Edge 159.0.4402.78, Brave 159.0.8154.113, Playwright Firefox 162.0.1, Playwright WebKit 27.2. Brave reports its Chromium version.

These are local behavior checks. They add zero public websites to the
compatibility score and measure no rendering, timing or hardware performance.

## Reproduce

Download the Windows x64 ZIP for [v2.0.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.0)
and [v2.0.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.1). Verify
the ZIP digest under `assets` and the extracted executable under
`executables.win32-x64` in the [v2.0.0 manifest](../v2.0.0/packages.json)
and [v2.0.1 manifest](../v2.0.1/packages.json). Match the executable digest
to each report's `dashdom_sha256`.

From the repository root, use Python 3.11 or later with Playwright, its Firefox
and WebKit builds, and installed Edge. Supply your paths for Chrome for Testing
and Brave. Use fresh output names. The baseline exits with status 1 because four
recovery checks fail. The release exits with status 0 when all checks pass.

```powershell
python benchmarks/compat/recovery.py --dashdom .\v2.0.0\dashdom.exe --output before.json
python benchmarks/compat/recovery.py --dashdom .\v2.0.1\dashdom.exe --output after.json `
  --browser chrome --chrome "C:\path\to\chrome.exe" --browser edge `
  --browser brave --brave "C:\path\to\brave.exe" --browser firefox --browser webkit
```

Both reports use fixture SHA-256 `3f818070ff5161c689f32d430fc2f0162f331b92b208b8f0d5a7c5ea8f7af419`.
Recompute it without launching a browser from the repository root.

```python
import hashlib, json, runpy
r = runpy.run_path("benchmarks/compat/recovery.py")
payload = [r["CASES"], r["RESOURCES"], r["CSP"]]
encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
print(hashlib.sha256(encoded).hexdigest())
```
