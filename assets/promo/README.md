# DashDOM browser benchmarks

[**Open the interactive dashboard**](https://dattadhebe.github.io/dashdom/race.html) · [View the HTML source](https://github.com/DattaDhebe/dashdom/blob/main/docs/race.html)

Select **Play race** to see all six browser icons move at speeds based on the recorded times. Use **Chart** to return to the exact measurements.

| Explore a result | What it shows |
| --- | --- |
| [Median time](https://dattadhebe.github.io/dashdom/race.html) | DashDOM took 68.9 ms for a typical round of 20 local tasks. |
| [95th percentile](https://dattadhebe.github.io/dashdom/race.html?metric=p95) | 95% of DashDOM rounds finished in 82.4 ms or less. |
| [Accuracy](https://dattadhebe.github.io/dashdom/race.html?metric=accuracy) | All six browsers returned 1,600 correct answers each. |

Compare individual tasks in [documents](https://dattadhebe.github.io/dashdom/race.html?task=documents), [text extraction](https://dattadhebe.github.io/dashdom/race.html?task=extraction), [dynamic JavaScript](https://dattadhebe.github.io/dashdom/race.html?task=dynamic), [forms](https://dattadhebe.github.io/dashdom/race.html?task=forms) or [navigation](https://dattadhebe.github.io/dashdom/race.html?task=navigation). **Copy link** shares the selected comparison.

## How the test ran

DashDOM v2.1.1 used MCP. Chrome for Testing, Microsoft Edge, Brave and the Playwright builds of Firefox and WebKit used Playwright. The test used warm sessions on Windows 11. DashDOM skips rendering work that desktop browsers may perform. Startup, live sites and model inference were excluded.

The two trials had 40 rounds each. Machine load varied and the local server logged four connection resets. All 80 rounds are included. Open **How we tested** for the trial medians.

[Timing report](https://github.com/DattaDhebe/dashdom/blob/6ef43cc2bbcc6009dd8981cf274626289a6532ae/docs/results/release-windows/v2.1.1/timing/report.json) · [Test setup](https://github.com/DattaDhebe/dashdom/blob/main/docs/results/v2.1.1/README.md#windows-zip-comparison)
