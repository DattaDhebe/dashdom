# DashDOM engine checks for cf23c3d

[Source](https://github.com/DattaDhebe/dashdom/commit/cf23c3daa24fb5ea85f5982e30350a808d289cea) ·
[Linux x64 job](https://github.com/DattaDhebe/dashdom/actions/runs/52596251041/job/162750230310)

This is a v1.2.0 development build. The executable identified itself as
1.1.0 before the version bump. Use the source commit and executable hash
in each report to distinguish it from the v1.1.0 release.

## Correctness

| Check | Evidence |
| --- | --- |
| JavaScript URL constructor | [987 passes, zero skips, zero regressions](urls.json) |
| Scripted actions | [57 passes across 57 local tasks](local-actions.json) |
| Concurrent sessions | [10 pending at once and 60/60 checks in one process](sessions.json) |
| Playwright 1.66.1 | [115/117 in both clients on Linux](playwright-linux.json) and [the same result on Windows](../playwright/) |

The [Windows reference run](../playwright/chromium.json) used Chrome for Testing.
The API suite exercises controlled local pages. For live website observations
see the [100-site read study](../web-reads/).
