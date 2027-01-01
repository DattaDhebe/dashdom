# Public page reads with JavaScript

[Interactive results](../../compatibility.html) · [Test definition](../../../benchmarks/compat/#public-reads-with-javascript) · [100 sites](../../../benchmarks/compat/sites.csv)

## Development build 0cdcfcc

The [tenth Linux run](https://github.com/DattaDhebe/dashdom/actions/runs/53132695532)
tested [0cdcfcc](https://github.com/DattaDhebe/dashdom/commit/0cdcfcc7438471dce4d55680b934a3d2424b3dff)
on 1 January 2027 UTC. The [recording](0cdcfcc.json) preserves the run
record and all 100 ordered first attempts. The plan, script recovery
policy, request budgets and scoring rules stayed fixed.

![17 clean matches, 48 partial matches and 35 other outcomes across 100 sites.](../../../assets/public-reads-0cdcfcc.svg)

The browser captured 84 original HTML responses. Of the 80 that contained
the answer, 17 yielded a clean match and 48 a partial match. The remaining
15 did not yield a match. All 65 matches were present before JavaScript.
The [dashboard](https://dattadhebe.github.io/dashdom/compatibility.html?run=0cdcfcc)
shows the following changes when **Only changes since 5a448ef** is active.

| Site | 5a448ef | 0cdcfcc |
| --- | --- | --- |
| GNU | Request failed | Access error |
| Le Monde | Script failure during initialization | Partial match |
| El País | Partial match | HTTP 403 |

Le Monde produced the requested text alongside three blocked script
sources and four exceptions. Six of the seven JavaScript failures were
during initialization. The European Space Agency page still failed at
that stage. The site returned different results under the restricted
[local replay](../worker-blobs/) and the live test. The study cannot
isolate code effects from changes in content or access. Use the fixed
[message channel cases](../message-channels/) for a direct comparison.

## Development build 5a448ef

The [ninth Linux run](https://github.com/DattaDhebe/dashdom/actions/runs/53113696121)
tested [5a448ef](https://github.com/DattaDhebe/dashdom/commit/5a448ef8d3e963e779048268d963cb2e093cd7a8)
on 1 January 2027 UTC. The [recording](5a448ef.json) contains the single
run record and all 100 ordered site records from the workflow log. The
plan, script recovery policy and request limits stayed fixed.
[Explore the five changed outcomes](https://dattadhebe.github.io/dashdom/compatibility.html?run=5a448ef)
by selecting **Only changes since 6b82827**.

![Of 100 sites, 17 matched cleanly, 48 matched after a script issue and 35 missed or were unavailable.](../../../assets/public-reads-5a448ef.svg)

DashDOM captured 85 original HTML responses. Of the 81 containing the
requested phrase, 17 matched cleanly, 48 matched despite a script issue
and 16 did not yield a match. All 65 matches were already in the HTML.
Each row follows the same sites from the eighth run to the ninth.

| Result on 6b82827 | Now clean | Now partial | Now missed or unavailable | Total |
| --- | ---: | ---: | ---: | ---: |
| Clean | 17 | 0 | 1 | 18 |
| Partial | 0 | 45 | 1 | 46 |
| Missed or unavailable | 0 | 3 | 33 | 36 |
| **Total** | **17** | **48** | **35** | **100** |

| Site | 6b82827 | 5a448ef |
| --- | --- | --- |
| GNU | Clean | Request failed |
| Ubuntu | Timeout | Partial |
| European Space Agency | Partial | Script failure during initialization |
| MIT OpenCourseWare | Script failure after initialization | Partial |
| El País | HTTP 403 | Partial |

NHK remained partial. Its exception count fell from two to zero while
one script source remained blocked. It made three subrequests, up from
two. The two studies each recorded eight JavaScript failures. Seven
occurred during initialization in this run, up from six.

Live content and availability vary. These results cannot isolate the
effect of a code change. The [inline frame comparison](../frame-reads/)
uses fixed inputs to check whether a parent script can prepare and
read a document in a hidden frame.

## Development build 6b82827

The [eighth Linux run](https://github.com/DattaDhebe/dashdom/actions/runs/53091236495)
tested [6b82827](https://github.com/DattaDhebe/dashdom/commit/6b82827bc0b579592fddc7a38a91697c7d395d68)
on 1 January 2027 UTC. The [recording](6b82827.json) preserves all
100 first attempts. The plan, script recovery policy and request
limits were unchanged. [Explore the results](https://dattadhebe.github.io/dashdom/compatibility.html?run=6b82827).

![Of 100 sites, 18 matched cleanly, 46 matched after a script issue and 36 missed or were unavailable.](../../../assets/public-reads-6b82827.svg)

DashDOM captured 84 original HTML responses. Of the 80 containing the
requested phrase, 18 matched cleanly, 46 matched despite script issues
and 16 did not yield a match. All 64 matches were already in the
original HTML. Each row below follows the same sites from the seventh
run to the eighth.

| Result on 00e2b0d | Now clean | Now partial | Now missed or unavailable | Total |
| --- | ---: | ---: | ---: | ---: |
| Clean | 17 | 0 | 0 | 17 |
| Partial | 0 | 46 | 2 | 48 |
| Missed or unavailable | 1 | 0 | 34 | 35 |
| **Total** | **18** | **46** | **36** | **100** |

GNU moved from an access error to a clean match on a page with zero
script candidates. Two partial matches became timeouts. Ubuntu had
no HTML control in the new run. Hindi Wikipedia did initialize and
made six subrequests, including one denial. The earlier run recorded
four subrequests with no denials.

Both runs recorded eight JavaScript failures, six during initialization
and two afterward. The scripts and network responses can change between
runs. These observations cannot isolate the effect of the timer changes.
The [fixed Vue transition](../scheduled-callbacks/) exercises a case
where the expected text was absent until the callbacks finished.

## Development build 00e2b0d

The [seventh Linux run](https://github.com/DattaDhebe/dashdom/actions/runs/53086527881)
tested [00e2b0d](https://github.com/DattaDhebe/dashdom/commit/00e2b0de6367e5009040c595ac028ca43925d926)
on 1 January 2027 UTC. The [recording](00e2b0d.json) contains all
100 first attempts. The plan, selectors, phrases and request limits
stayed fixed. Both builds used script recovery. This build also counts
eligible errors from timers and idle callbacks as script issues.
[Explore the results](https://dattadhebe.github.io/dashdom/compatibility.html?run=00e2b0d).

![Of 100 sites, 17 matched cleanly, 48 matched after a script issue and 35 missed or were unavailable.](../../../assets/public-reads-00e2b0d.svg)

DashDOM captured 84 original HTML responses. Of the 80 containing the
requested phrase, 17 matched cleanly, 48 matched despite script issues
and 15 did not yield a match. All 65 matches were present in the
original HTML. Partial reads receive no clean-match credit.

| Result on bbfa588 | Now clean | Now partial | Now missed or unavailable | Total |
| --- | ---: | ---: | ---: | ---: |
| Clean | 16 | 0 | 0 | 16 |
| Partial | 0 | 42 | 1 | 43 |
| Missed or unavailable | 1 | 6 | 34 | 41 |
| **Total** | **17** | **48** | **35** | **100** |

Arch Linux returned a clean match after an access request failure.
Ubuntu moved from a timeout to a partial match. Le Monde moved from
a partial match to a JavaScript error during initialization.

Five sites that previously failed after initialization returned partial
matches. All five had the same number of script candidates and requests
in both runs. The table counts recovered exceptions only. Blocked
scripts are tracked separately in the recording.

| Site | Exceptions on bbfa588 | Exceptions on 00e2b0d |
| --- | ---: | ---: |
| Go | 0 | 1 |
| NIST | 0 | 1 |
| WHO | 1 | 3 |
| International Committee of the Red Cross | 3 | 5 |
| Hindi Wikipedia | 0 | 1 |

JavaScript errors after initialization fell from seven to two.
MIT OpenCourseWare and OpenStax still failed at that stage. Six
other sites failed during initialization. Next.js, CERN and USGS each
reached the diagnostic cap of 65 candidates at the 64-script limit.

Each run used fresh responses. The results cannot isolate why an
individual site changed. The [local jQuery test](../jquery/#independent-ready-handlers)
holds the inputs fixed and verifies both the recovered text and the
exception count.

## Development build bbfa588

The [sixth Linux run](https://github.com/DattaDhebe/dashdom/actions/runs/53027280276)
tested [bbfa588](https://github.com/DattaDhebe/dashdom/commit/bbfa5881ae2c3f6584de22ce5434df531acbf03b)
on 31 December 2026 UTC. Both development builds report version 2.1.1.
The [recording](bbfa588.json) identifies the source commit and executable.
The same 100 tasks ran with the same selectors, phrases, request limits
and script recovery policy. [Inspect each site](https://dattadhebe.github.io/dashdom/compatibility.html?run=bbfa588).

![Of 100 sites, 16 matched cleanly, 43 matched after a script issue and 41 missed or were unavailable.](../../../assets/public-reads-bbfa588.svg)

DashDOM captured 82 original HTML responses. Of the 78 containing the
requested phrase, 16 matched cleanly, 43 matched after script issues
and 19 failed to return the requested phrase. All 59 matches were
already present in the HTML. No clean match required JavaScript.

| Result on 256471c | Now clean | Now partial | Now missed or unavailable | Total |
| --- | ---: | ---: | ---: | ---: |
| Clean | 16 | 0 | 2 | 18 |
| Partial | 0 | 40 | 5 | 45 |
| Missed or unavailable | 0 | 3 | 34 | 37 |
| **Total** | **16** | **43** | **41** | **100** |

Of the two lost clean reads, Arch Linux failed at the access request
and Hindi Wikipedia reported a JavaScript error. Go, MIT OpenCourseWare,
Mexico's government portal and WHO also reported JavaScript errors
after partial reads. Ubuntu timed out. Preact, Brazil's government portal
and Le Monde moved to partial matches.

All five sites that went from a match to a JavaScript error returned
HTTP 200 and contained the expected text in the HTML. Mexico's portal
failed during initialization. The other four passed initialization
before the error. Across all 12 JavaScript errors, five occurred during
initialization and seven after it. The recording omits error messages.

Each run fetched fresh responses. The counts alone cannot isolate the
effect of the engine changes. The separate [jQuery comparison](../jquery/)
keeps the local page and library bytes fixed and requires a scripted
result after a click. It contributes no points to this study.

## Development build 256471c

The [fifth Linux run](https://github.com/DattaDhebe/dashdom/actions/runs/53018902031)
tested [256471c](https://github.com/DattaDhebe/dashdom/commit/256471ca8286b02925fb50db7a232bc8cae17845)
on 31 December 2026 UTC. This development build reports the same version
as v2.1.1 and includes subsequent JavaScript changes. The
[100 observations](256471c.json) identify the source and executable.
The previous selectors, phrases, request limits and recovery policy stayed fixed.

![Of 100 sites, 18 matched cleanly, 45 matched after a script issue and 37 missed or were unavailable.](../../../assets/public-reads-256471c.svg)

DashDOM captured 84 original HTML responses for comparison. Of the
80 containing the requested phrase, 18 matched cleanly and 45 matched
after script issues. All 63 matches were present in the original HTML.
No match required JavaScript to produce the target text. The other 37
sites remain in the denominator. [Inspect each site](https://dattadhebe.github.io/dashdom/compatibility.html?run=256471c).

| v2.0.1 result | Now clean | Now partial | Now missed or unavailable | Total |
| --- | ---: | ---: | ---: | ---: |
| Clean | 15 | 0 | 1 | 16 |
| Partial | 3 | 43 | 2 | 48 |
| Missed or unavailable | 0 | 2 | 34 | 36 |
| **Total** | **18** | **45** | **37** | **100** |

Rust, Ruby and Fedora moved from partial to clean. The Rust Book recorded
zero script exceptions, down from four. GNU went from a clean read to
a request failure. MDN and GOV.UK changed from script failures to partial
reads. Brazil's government portal timed out and El País returned an HTTP
error. Both had been partial matches.

Each run fetched the pages again. Network and content changes can affect
the comparison. The [local Rust Book experiment](../document-256471c/)
holds the inputs fixed and checks two controls that require JavaScript.

## v2.0.1 recovery

The [fourth Linux run](https://github.com/DattaDhebe/dashdom/actions/runs/52761524248)
used [988061b](https://github.com/DattaDhebe/dashdom/commit/988061b09bb71f1d93e01fd607a937331a406894)
and the same 100 read tasks, policies, selectors and request budgets.
The [results](988061b.json) preserve every first attempt and the worker
digest. [Filter by outcome](../../compatibility.html?run=988061b).

![The patch recorded 16 clean matches, 48 partial matches and 36 other outcomes across 100 sites.](../../../assets/public-reads-988061b.svg)

The worker captured 86 HTML controls. Of the 82 containing the phrase,
16 matched cleanly and 48 matched after a script issue. Nine stopped
on JavaScript errors, seven timed out and two lost the phrase. No match
required scripts to reveal the text.

### Changes since the v2.0 preview

| Previous result | Now clean | Now partial | Now missed | Previous total |
| --- | ---: | ---: | ---: | ---: |
| Clean | 16 | 2 | 0 | 18 |
| Partial | 0 | 32 | 1 | 33 |
| Missed | 0 | 14 | 35 | 49 |
| **Total** | **16** | **48** | **36** | **100** |

JavaScript failures decreased from 23 to 10. Fourteen of the earlier
failures returned partial matches, including Dart, Vue and Open Library.
NIST moved from a partial match to a JavaScript failure. The web.dev
and Angular reads each reported a blocked source and moved from clean
to partial. Both still returned the expected phrase.

The [recovery counters](../../CRAWLING.md#partial-reads) now include
skipped static module roots, ordinary startup listener errors and late
classic script failures. Each run fetched fresh pages. The counts alone
cannot distinguish engine changes from changes to those pages or their
availability. Partial matches receive no credit toward website compatibility.

## v2.0 preview

The [third run](https://github.com/DattaDhebe/dashdom/actions/runs/52731477219)
tested [ac42533](https://github.com/DattaDhebe/dashdom/commit/ac42533ee5f6c7c11bc69b7c962b7e6a1ad25a02)
on Linux with the same recovery settings as [5fd2016](recovery.json).
The [report](ac42533.json) preserves the ordered site classifications,
worker digest, script policy, frozen plan hash and times recorded by CI.
[Open this run](../../compatibility.html?run=ac42533) to inspect its filters and raw data.

![The v2.0 preview recorded 18 clean matches, 33 partial matches and 49 other outcomes across 100 sites.](../../../assets/public-reads-ac42533.svg)

The worker obtained 86 HTML controls. The original response contained
the expected text on 82 sites. Of these, 18 matched cleanly and 33
matched after a script issue. Another 22 stopped on a script error,
seven timed out and two lost the match after scripts ran. No clean or
partial match required scripts to reveal the expected text.

### How the same sites changed

Each cell counts sites in both runs. Read across a row to follow the
sites that shared a result in the earlier run. Misses include unavailable
pages, timeouts and access failures.

| Earlier result | Now clean | Now partial | Now missed | Earlier total |
| --- | ---: | ---: | ---: | ---: |
| Clean | 16 | 0 | 0 | 16 |
| Partial | 0 | 31 | 1 | 32 |
| Missed | 2 | 2 | 48 | 52 |
| **Preview total** | **18** | **33** | **49** | **100** |

The Angular and GNU tasks now matched cleanly. Julia and NIST changed
from script failures to partial reads. The arXiv task timed out after
an earlier partial read. Each run made new requests. These observations
cannot separate changes in the engine from changes in site content and
availability. They cover individual text reads, with no interaction scores.

## Earlier recovery chart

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
python -B scripts/test_read_dashboard.py
python -B scripts/check_read_dashboard.py
python -B scripts/render_public_reads.py --check
python -B scripts/check_read_dashboard.py --chromium /path/to/chrome
```
