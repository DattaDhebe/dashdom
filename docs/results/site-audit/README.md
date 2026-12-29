# Website compatibility audit

The [v1.0.0 audit](../v1.0.0/#public-static-extraction) records 63
original and 73 reviewed passes out of 100 hosts in each browser.
The [v0.9.0 run](../v0.9.0/#public-static-extraction) had 65 and 75.
Two previously passing sources were unavailable in the latest run.
See the [v0.7.0 first attempts and separate follow-up](v070.md)
for the earlier Windows release check, its collection interruption and the setup
page regression discovered by replaying the project’s own JavaScript.
The historical audit below retains its original results.

This Windows run measures a single static extraction task per public site.
A separate local suite exercises JavaScript. The public pages ran with
JavaScript disabled. The results cannot establish 90% compatibility across
websites, frameworks or user journeys.

## Public static extraction

The [original replay](../compat-windows/static-replay-2.json) had 62 passes
and 11 shared failures on 73 collected documents for each of DashDOM,
Chrome, Edge and Firefox. That is 84.93% among available documents and
62% of all 100 candidates. Each browser missed the same 11 expectations.

The [paired run](paired.json) started on December 28, 2026 at 19:06 UTC.
All 73 attempted documents were available. Of those, 49 had the same
SHA-256 digest as the original replay. Each engine produced the same
outcome for every check in both versions.

| Engine | Original v1, available | Reviewed v2, available | Original v1, all 100 | Reviewed v2, all 100 |
| --- | ---: | ---: | ---: | ---: |
| DashDOM | 62/73 | 72/73 | 62% | 72% |
| Chrome | 62/73 | 72/73 | 62% | 72% |
| Edge | 62/73 | 72/73 | 62% | 72% |
| Firefox | 62/73 | 72/73 | 62% | 72% |

Reviewed v2 reached 98.63% among collected documents. The ten additional
passes come from changing the checks. The same executable evaluated both
versions. All four engines still missed the NASA link in both versions.
The NASA page differed between inspection and replay, and the check
examines only the first 100 matches with markup-based visibility filtering.
The reports cannot identify the cause. We retained the failure.

### How we checked the 11 failures

We inspected the eleven previously accessible pages using the same
robots-aware collector and Python's HTML parser, looking at static titles,
headings and anchors. [Inspection digests](inspection.csv) match the prior
replay in six cases. An asterisk below marks the other five. For those
five we cannot reconstruct the exact content returned during the older run.

We recorded the [v2 expectations](../../../benchmarks/compat/expectations-v2.csv)
before a second collection. The [original list](../../../benchmarks/compat/sites.csv)
remains unchanged. The selector and text are shown together below.

| Host | Original check | New check and reason |
| --- | --- | --- |
| kotlinlang.org | h1 / Kotlin | title / Kotlin Documentation. The static shell lacked an h1. |
| redis.io | title / Redis | h1 / Welcome to Redis Docs. The title only said Docs. |
| www.nasa.gov * | link / Missions | link / News & Events. A named link in the static navigation prompted a different task. The reason the Missions check failed remains uncertain. |
| www.esa.int | title / ESA | h1 / European Space Agency. The title only said Homepage. |
| www.nist.gov * | title / NIST | title / National Institute of Standards and Technology. The title used the full name. |
| www.isro.gov.in | title / ISRO | title / Indian Space Research Organisation. The title used the full name. |
| www.gov.uk * | h1 / GOV.UK | h1 / government services and information. The heading described the services, and the title contained the brand. |
| www.gob.mx * | title / gob.mx | title / Portal Gob MX. The title used spaces. |
| www.icrc.org | title / Red Cross | h2 / International Committee of the Red Cross. The title used ICRC, and the section heading gave the full name. |
| www.fao.org | title / FAO | title / Food and Agriculture Organization of the United Nations. The title used the full name. |
| www.wto.org * | title / WTO | title / World Trade Organization. The title used the full name. |

The revised checks were chosen after looking at these sites. They measure
those specific tasks and offer no independent estimate of performance on
unseen websites. We kept every original check and ran revised checks in
fresh browser contexts against identical bytes. Unchanged checks use the
original result. Only digests, outcomes and timing metadata are retained.

### The 27 sources excluded from fresh requests

The prior collector reported the following reasons. Each excluded host is
marked `carried_forward` in the paired data. The latest run did not check
whether those conditions have changed.

| Prior collector outcome | Hosts |
| --- | ---: |
| Transport or encoding error | 7 |
| Document HTTP 403 | 5 |
| Document HTTP 301 | 3 |
| Robots HTTP 301 | 3 |
| Robots HTTP 403 | 3 |
| Robots response was not plain text | 3 |
| Robots HTTP 503 | 1 |
| Robots HTTP 202 | 1 |
| Unsupported robots pattern | 1 |

No redirects were followed. Missing sources count against coverage of the
100 selected sites and stay outside the denominator for extraction success.
To measure 90 successes on the original list, at least 17 more sources would
need to become available under the collection policy, even if all 73 other
checks passed.

## Local JavaScript regression

The [earlier binary](offline-before.json) passed 14 of 15 local tasks.
It timed out waiting for a calculated invoice total. Parsing a row in
a generic body discarded the table cells. DashDOM now parses fragments
in the insertion context, including a table footer for the invoice.

The [new local run](offline.json) passed all 15 tasks in each of DashDOM,
Chrome, Edge and Firefox. All 15 input digests match between runs. Five
cases are static and ten use JavaScript. The eight new scripts cover
table rendering from computed data, multi-select form serialization,
link construction, event order, module error recovery, timed DOM
replacement, storage and fresh contexts. These local tasks do not
contribute to the public score.

## Reproduce and verify

See the [runner instructions](../../../benchmarks/compat/README.md) for
browser setup, offline runs and optional public collection. The following
commands verify the stored comparison without contacting public sites.

```sh
python -B benchmarks/compat/test_compat.py -v
python -B benchmarks/compat/score.py docs/results/site-audit/paired.json
python -B benchmarks/compat/score.py docs/results/site-audit/paired.json --require-90 reviewed
```

The last command is expected to exit 1. Both versions of the score retain all
100 candidates. Individual browser versions and UTC start times are stored in
each JSON report. The public comparison and earlier local run used a saved
release binary. The new local run used an optimized source build containing the
fragment fix and Content Security Policy changes. Both identify as
DashDOM 0.6.0. Timings here include different
launch costs and are unsuitable for speed comparisons.

| DashDOM build | SHA-256 of Windows executable |
| --- | --- |
| Public and earlier local | `95f5134e7defd70d0492b4525640fd97b9e78653b1e0f798359e3cfa8258e009` |
| New local | `95d32622067df621bbfe6d36de6efaa5d417137738dd0aef5e4f3779f23aa0c2` |
