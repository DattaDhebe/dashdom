# Public page reads with JavaScript

[Interactive results](../../compatibility.html) · [Test definition](../../../benchmarks/compat/#public-reads-with-javascript) · [100 sites](../../../benchmarks/compat/sites.csv)

![Each group contains ten sites. The chart distinguishes clean matches, partial matches and all other outcomes.](../../../assets/public-reads.svg)

## Read recovery

The [second run](https://github.com/DattaDhebe/dashdom/actions/runs/52583230696)
used [5fd2016](https://github.com/DattaDhebe/dashdom/commit/5fd2016614fc68da1b371757b56802a16b21cbc5)
with [recovery enabled](../../CRAWLING.md#partial-reads). It used the same
100 tasks, selectors, language settings and request budgets as the initial
run. It fetched fresh responses. The [raw data](recovery.json) includes
all failures and the original HTML control when available.

| Outcome | Strict baseline | Recovery enabled |
| --- | ---: | ---: |
| Match without a recorded startup script failure | 17 | 16 |
| Match after a recorded failure | 0 | 32 |
| Expected text missing after scripts | 1 | 3 |
| Script failure stopped the read | 20 | 28 |
| Origin restriction stopped the read | 37 | 1 |
| Page timeout | 2 | 6 |
| Access, request or HTTP status failure | 23 | 14 |
| Total | 100 | 100 |

The second run captured 85 controls. The expected phrase was present in
81 of them, including every clean and partial match. The TypeScript site
timed out after initialization on its second visit. It was the only
previously successful read that failed. A candidate script or a successful
read cannot tell us whether every script executed. At least one startup
resource was refused on 45 pages and an exception was recorded on 43.
These categories overlap.

The two runs used different binaries and separate network requests.
The counts describe each observation and cannot isolate the effect of
any single code change. The next test cohort needs read-only tasks where
the expected result is initially absent and a script or interaction
produces it.

## Initial run

The [Linux job](https://github.com/DattaDhebe/dashdom/actions/runs/52580287620)
used development commit [c450ad2](https://github.com/DattaDhebe/dashdom/commit/c450ad232779936090b2c61779db9346daaaf85e)
on 29 December 2026. The [report](baseline.json) records all 100 tasks,
the plan and binary hashes and the build's version string. This source
build includes changes after the v1.0.0 tag.

| Observation | Sites |
| --- | ---: |
| Planned reads | 100 |
| HTML control available | 83 |
| Expected phrase in that original HTML | 79 |
| Expected phrase after initialization and a quiet interval | 17 |
| Matched only after scripts | 0 |

All 17 successful reads were also possible from the original HTML.
Of the 37 origin errors, 35 occurred after a control was captured. The
initial loader stopped when a required external resource was refused.
The other failure categories included 20 script failures, ten request
failures, eight access failures, five HTTP status errors, two timeouts
and one text mismatch. An error label alone does not identify the cause
of an individual site failure.

This run evaluates a single read per site. A site can change between
runs. Its static control always uses the exact response used by the scripted
task. Do not add results from separate runs, static replay or local actions
to the public score. The broader 90% interactive website target is unverified.

## Check the dashboard

Run these commands from the repository root. The optional browser check
requires Python Playwright and a local Chrome or Chromium executable.
It serves the recorded results over loopback and makes no public site requests.

```sh
python -B scripts/check_read_dashboard.py
python -B scripts/render_public_reads.py --check
python -B scripts/check_read_dashboard.py --chromium /path/to/chrome
```
