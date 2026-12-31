# Playwright over CDP

The [searchable matrix](https://dattadhebe.github.io/dashdom/playwright.html)
covers 117 predefined non-rendering operations. The Windows x64 download
for v2.1.1 passed **116/117 (99.1%)** in both Playwright clients. The 90% API
target requires 106 paired passes. Each run used the bridge from the matching
source and the executable extracted from the published ZIP. The
[replay check](../../../scripts/compare_windows_releases.py) verifies the binary
digest against each package record. All seven Windows releases matched the individual
outcomes from the v1.4 development run. Repeating the Chrome comparison returned
the same binary digest and all 234 client results as the saved reference.

| Windows x64 run | Python | Node.js | Passed in both |
| --- | ---: | ---: | ---: |
| [DashDOM v2.1.1 ZIP](../release-windows/v2.1.1/playwright.json) | 116 | 116 | 116 |
| [DashDOM v2.1.0 ZIP](../release-windows/v2.1.0/playwright.json) | 116 | 116 | 116 |
| [DashDOM v2.0.2 ZIP](../release-windows/v2.0.2/playwright.json) | 116 | 116 | 116 |
| [DashDOM v2.0.1 ZIP](../release-windows/v2.0.1/playwright.json) | 116 | 116 | 116 |
| [DashDOM v2.0.0 ZIP](../release-windows/v2.0.0/playwright.json) | 116 | 116 | 116 |
| [DashDOM v1.9.0 ZIP](../release-windows/v1.9.0/playwright.json) | 116 | 116 | 116 |
| [DashDOM v1.8.0 ZIP](../release-windows/v1.8.0/playwright.json) | 116 | 116 | 116 |
| [DashDOM development bridge](dashdom.json) | 116 | 116 | 116 |
| [Chrome for Testing 159.0.8154.112](chromium.json) | 117 | 117 | 117 |

## What changed

- [The load check](../../../integrations/cdp/matrix/controls.py) now passes.
  The client observes zero load events when navigation commits, then one
  event and the external script's completion marker after waiting for load.
  The bridge acknowledges the committed frame before finishing child-frame
  discovery and reporting load. The native worker still waits for initial
  scripts, so commit timing cannot measure when HTTP headers arrived.
- [The locator check](../../../integrations/cdp/matrix/elements.py) still
  reports a client error for `read.all`. After enumerating the locators the
  test requests each row's `data-code` in order. The bridge retains the
  worker's sensitive-attribute restriction.

## Method

The [runner](../../../integrations/cdp/matrix/) exercised Playwright 1.66.1
on local fixtures with a fresh connection for each group and client. Python
and Node.js share driver code. Each operation in the
[fixed manifest](../../../integrations/cdp/matrix/v1.tsv) counts once and
requires the expected result in both clients. Both clients completed every
operation. CI checks each previously passing result separately.

The Windows GNU debug worker reports version 1.3.0. Its executable SHA-256
is in [the paired report](dashdom.json). We tested the worker and
[bridge from 1638528](https://github.com/DattaDhebe/dashdom/commit/1638528941de2e101a2ecbb27db304dc50ff9514).
The SHA-256 of the [bridge](../../../integrations/cdp/playwright_bridge.py)
with LF line endings is `4c78fc6c11b3ea8ff9474e5921b572d81dc771dae50f47c9a317517f262a4244`.
The new Chrome run used a fresh temporary profile on each connection.
Its binary digest and all 234 client outcomes matched the
[earlier reference](chromium-cf23c3d.json).

## Earlier checks

The [Windows development report](dashdom-cf23c3d.json) recorded **115/117**
for the [cf23c3d](https://github.com/DattaDhebe/dashdom/commit/cf23c3daa24fb5ea85f5982e30350a808d289cea)
candidate. Its version string was 1.1.0 during v1.2 development.
[30c20a6](https://github.com/DattaDhebe/dashdom/commit/30c20a6f828e56a948d840ead74fa611f64bda11)
recorded that executable's digest and the
[matching Linux x64 results](../engine-cf23c3d/playwright-linux.json).
The [v1.2.1 tree](https://github.com/DattaDhebe/dashdom/tree/v1.2.1/docs/results/playwright)
retains that development report. See the separate
[v1.2.1 package checks](../v1.2.1/) for release measurements.
The [v1.3 development check on Linux](../engine-20b7a85/playwright-linux.json)
also passed 115 operations. Both earlier gaps involved the protected
attribute and delivery of the load event before the commit reply.

These controlled checks do not establish full Playwright compatibility or
the fraction of public websites DashDOM can read. See the
[bridge limits](../../../integrations/cdp/PLAYWRIGHT.md) and the
[website study](../web-reads/).
