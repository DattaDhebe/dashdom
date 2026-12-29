# Playwright over CDP · v1.2.0 development checks

The [searchable matrix](https://dattadhebe.github.io/dashdom/playwright.html)
covers **117 predefined non-rendering operations** across 12 groups.
The DashDOM development build passed **115/117 (98.3%)** in both Python
and Node.js. Chrome for Testing passed all 117 in both clients. The target
of 90% requires at least 106 paired passes.

| Engine | Python | Node.js | Passed in both |
| --- | ---: | ---: | ---: |
| [DashDOM development build](dashdom.json) | 115 | 115 | 115 |
| [Chrome for Testing 159.0.8154.112](chromium.json) | 117 | 117 | 117 |

## What failed

- [Locator.all](../../../integrations/cdp/matrix/elements.py) obtains a list,
  then the check reads each row's `data-code` in order. The worker treats
  this attribute name as sensitive and refuses the read. We retained both
  the privacy rule and the original test.
- [Page.wait_for_load_state](../../../integrations/cdp/matrix/controls.py)
  checks a delayed external script. The script completes, but the bridge
  has already delivered `load` by the time the navigation with
  `wait_until="commit"` returns. Code that must observe the interval
  between commit and load cannot rely on that timing.

## Method

These local runs used Playwright 1.66.1 on Windows x64, with fresh
loopback fixtures and one browser connection per group and client.
The Chrome reference used a new temporary profile for each connection.
The two clients share Playwright driver code. The data files identify
each executable by SHA-256. DashDOM was built from the development tree
in debug mode for Windows GNU. An [optimized Linux x64 run](https://github.com/DattaDhebe/dashdom/actions/runs/52596251041/job/162750230310)
of [cf23c3d](https://github.com/DattaDhebe/dashdom/commit/cf23c3daa24fb5ea85f5982e30350a808d289cea)
returned [identical outcomes](../engine-cf23c3d/playwright-linux.json) for every operation in both clients.
The development version string still reads 1.1.0.
The released 1.1.0 executable lacks the new APIs in this development tree.

Each entry in the [fixed manifest](../../../integrations/cdp/matrix/v1.tsv)
counts once. A passing entry requires the expected observation in both
clients. No missing results or exceptions count as passes. The
[runner](../../../integrations/cdp/matrix/) records partial runs for
debugging and rejects them for publication. CI checks each previously
passing API in each language against this baseline.

This measures selected automation behavior on controlled pages. It gives
no estimate of how many websites work. Pixel geometry, screenshots, video
and arbitrary browser-side evaluation remain outside the suite. Review
the [bridge limits](../../../integrations/cdp/PLAYWRIGHT.md) before
migrating a workflow.
