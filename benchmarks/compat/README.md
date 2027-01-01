# Browser compatibility checks

For the planned 300-workflow study, use the [offline registration
and scoring guide](ROSTER.md) and [first-attempt collector](COLLECT_ROSTER.md).
The collector includes offline tests for a single reviewed button. The
published 100-read baseline and its denominator remain unchanged.
The [live practice result](../../docs/results/scripted-preflight/) shows
how to check a scripted task before registration. For the separate local
worker comparison see [classic Blob workers](../../docs/results/worker-blobs/).

The [message channel comparison](../../docs/results/message-channels/)
checks two-way messages, delivery order and task scheduling. A separate
React probe verifies that the framework itself sends a scheduler message
before the test accepts the result.

Use the [local web API comparison](WEB_API.md) for MutationObserver and
Response behavior. These 16 cases have separate before and after reports.
The [module test](IMPORT_META.md) separately checks import maps, redirect
targets and the absence of extra requests during resolution.

## Rust Book navigation and theme

The [mdBook check](mdbook.py) serves a local copy of the Rust Book over
loopback. It first checks that a script-free read does not find the
generated controls. After the scripted page loads, it waits another
60 ms for the theme timer. The active sidebar link must have the book
title and point to `title-page.html`. The selected theme must be `Auto`.
The runner also checks that every referenced script was requested.

Use Python 3.11 or newer with a trusted local build. The default source
is the Rust Book in the active toolchain. If needed, install it with
`rustup component add rust-docs`. To use a specific installed edition
instead, pass `--book PATH` pointing at its directory containing `index.html`.

```sh
python -B benchmarks/compat/test_mdbook.py
python -B benchmarks/compat/mdbook.py --dashdom target/release/dashdom
```

With Playwright 1.66.1 installed, add `--chrome PATH` to check the same
assets in Chrome. The browser can request only the local resources in
the fixture. The JSON report includes the input and executable digests.
Compare reports only when the inputs match. Another Rust edition can
change the scripts or markup. This check measures local behavior and
adds no observations to the public website study.

## Public MCP read checks

The [eight-URL comparison](../../docs/results/mcp-reads/index.html) checks
Markdown phrases and the first matching CSS text on each page. Four rounds
give 64 reads. Five of the URLs are DashDOM documentation. Keep these
results separate from the representative website study.

Run this only when you intend to visit the eight [public URLs](../../docs/results/mcp-reads/cases.json)
with JavaScript enabled. Use Python 3.11 or newer and a trusted executable.
The script keeps private networking off, spaces each host's requests at
least 1.05 seconds apart and never retries a miss. It records outcomes,
tool counts and byte counts. It discards page bodies and error messages.

To reproduce the [second 64/64 run](../../docs/results/mcp-reads/v2.1.1-updated.json),
use the v2.1.1 binary and specify the exact bundle version on the desktop
setup page. Each run needs a new output path.

```sh
python -B benchmarks/compat/mcp_reads.py --dashdom target/release/dashdom --bundle-version 2.1.1 --output updated.json
```

By default the runner pins the bundle version from the checked-in
[`server.json`](../../server.json) before visiting any pages.
Use `--bundle-version 2.1.0` for the [original run](../../docs/results/mcp-reads/v2.1.1.json).
Its exact URL and filename no longer match the updated desktop page.
The other answers and all URLs, selectors and ordering stay fixed.

A worker timeout or broken connection stops the run. The output file
keeps the completed checks and identifies the interrupted step. The
command exits with a failure and gives no score for an incomplete run.

On the upstream repository, include `[mcp-reads]` in the head commit
message on a push to `main` to run this schedule on the Linux x64 package
after platform tests. The separate CI job saves the results for 30 days.
Regular pushes and pull requests skip these public visits.

Run `python -B benchmarks/compat/test_mcp_reads.py` for the offline checks.
The tests pin both the original answer file and the
[schedule](../../docs/results/mcp-reads/observations.csv). A successful
run of the offline tests alone contributes no public reads.

## Startup and script recovery

Run the five [local fixtures](recovery.py) against a trusted executable.
The checks use only loopback HTTP and need no browser driver in this mode.

```sh
python -B benchmarks/compat/test_recovery_fixture.py
python -B benchmarks/compat/recovery.py --dashdom target/release/dashdom
```

On Windows, append `.exe` to the binary name. Each page runs once with
strict handling and once with recovery. A strict check can require a
JavaScript error. Recovery must produce the expected text, original
HTML control, issue counts and request order. A missing dependency
must never execute the script that imports it.

The [published comparison](../../docs/results/recovery/) also runs the
fixtures twice per reference browser, with page scripts disabled and
enabled. Those controls check the expected document contents. The
DashDOM-specific counters and strict failures are separate assertions.
These five cases add no sites to the public study.

## Public reads with JavaScript

The [manual workflow](../../.github/workflows/compatibility.yml) runs
one 100-site pass on a non-root Linux runner. To repeat the recovery
study, select the revision and enable `recover`. Compare only reports
with the same plan hash and script policy. Keep the first run, including
timeouts and access denials. Each run uses fresh public responses,
so changes in outcomes alone cannot isolate the effect of the engine.

A push on a branch listed in the workflow can also opt in with
`[live-compat]` (strict) or `[live-recover]` (recovery) in its head commit.
Routine pushes run no public study.

The [live runner](live_workflows.py) fixes 100 read tasks across ten groups
and eleven language settings before any requests. It uses the reviewed
selectors and retains every original host, including earlier access failures.
Each task opens one URL and checks for a case-insensitive text fragment in
one of the first 100 matching elements after 300 ms of DOM and network quiet.
The runner collapses whitespace and compares with the same response before
scripts run. It counts matches that were already present separately from
matches that appeared after scripts ran.

```sh
python -B benchmarks/compat/live_workflows.py
python -B benchmarks/compat/test_live_workflows.py
# Optional live audit on a compatible non-root Linux host
python -B benchmarks/compat/live_workflows.py --live --dashdom target/release/dashdom --output public-js-read.json
```

The first two commands run offline. The explicit live audit starts up to
four independent [confined workers](../../integrations/isolation/linux_sandbox.py).
Each uses HTTPS, anonymous same-origin GETs, robots rules, at least two
seconds between requests, up to three document attempts including redirects,
eight script requests and an 80-second process limit. It follows no links.
Only classifications, declared site identifiers, counters and run metadata
are recorded. A timeout, denial or failed expectation stays in the denominator.
An initialization failure can retain a static match but earns no settled read.

These are public information retrieval tasks. Even a successful scripted
read does not establish that the site requires JavaScript, that all of its
scripts succeeded or that its interactive features work. The corpus favors
documentation and public information. Keep [local action workflows](INTERACTIONS.md),
static replay and public reads separate.

The optional `--recover-scripts` mode uses the same tasks and request
budgets. A successful read with any [script issue](../../docs/CRAWLING.md#partial-reads)
is classified as `partial_match` and excluded from `matched`. Starting
in 2.0.1 the counters include skipped module roots, ordinary startup
listener errors and delayed classic script failures. Historical runs
used narrower diagnostics.
The result keeps the before-script match and script issue counts. An
unchanged text match alone cannot verify that an interaction worked.

## Static replay

The [corpus](sites.csv) lists 100 candidate public HTTPS pages on distinct
hosts. Each row specifies a language, CSS selector and expected text fragment.
These are test inputs. A site counts as checked only if the run collected its
document and the engine processed it. The list has no guarantee of availability
or permanent wording.

## Run the local checks first

Use Python 3.11+ from the repository root. The first command tests the runner
with mocked public requests. The second exercises a real DashDOM executable on
20 local pages. On Windows add `.exe` to the executable path.

```sh
python -B benchmarks/compat/test_compat.py -v
cargo build --locked
python -B benchmarks/compat/run.py --dashdom target/debug/dashdom
```

The original seven cases include five static pages, a timer and a module
that clicks a button. Eight more local pages exercise JavaScript for
invoice totals, multi-select form data, pagination links, click event order,
missing-module recovery, replacement of Arabic content, storage writes
and a fresh context.

Five further workflows require a single exact result after whitespace
normalization. Duplicates, stale content and extra matches fail the check.

| Workflow | What the page does |
| --- | --- |
| `superseded-search` | Cancel a pending timer with `AbortController`, then render the result for a longer prefix. The data is in memory. |
| `history-roundtrip` | Save two views at the same URL, mutate the original state object and verify both views on Back and Forward. |
| `changing-filters` | Build a Marathi city picker, replace a previous selection and compare visible labels and submitted field values. |
| `delegated-tabs` | Handle a click on a nested label and read the selected tab and visible panel. |
| `load-more` | Append a delayed second page of results, skipping a repeated item and preserving order. |

These workflows use the same answers across engines and run without
subrequests. All 20 checks are scored separately from public pages.
For a longer workflow with
agent-driven actions, use [the train exercise](../../scripts/compare_routes.py).

## Replay project pages offline

Use the checked-in website for an additional JavaScript regression test.
This command requires only Python’s standard library and a local DashDOM
binary. It serves two pages over loopback, runs their existing scripts and
checks four exact answers after collapsing whitespace. The source command
and bundle URL must match the version in `server.json`.

```sh
python -B benchmarks/compat/project_pages.py --dashdom target/debug/dashdom --current
```

Without `--current` the runner requires the two deployed v0.7.0 page
digests and four fixed answers. Use `--pages PATH` to supply that revision
of `install.html` and `agents.html` from another checkout. The runner
normalizes CRLF to LF before verifying the HTML. The same Chrome, Edge
and Firefox options shown below also work here. These checks cover one
project-owned site and contribute zero passes to the public corpus.

## Check which results require JavaScript

The [snapshot runner](js_snapshots.py) reads exactly the same local bytes
twice per engine in fresh sessions. The first read disables scripts. The
second enables inline JavaScript. A `js_verified` result requires one exact
answer after collapsing whitespace and a successful control read that
either found no match or returned a different value. A script-off match
is `already_static`. A broken control counts as `control_failed`. Failed
script-on checks retain their reason. The runner never downloads a page.

Try a separate demonstration on the checked-in Spanish booking and reading
pages and the developer challenges page. Use the optional reference browser
flags below for a paired run.

```sh
python -B benchmarks/compat/js_snapshots.py --project --dashdom target/debug/dashdom
```

For a reviewed site sample, prepare a **private** folder of authorized,
trusted, self-contained UTF-8 HTML files, each at most 2 MiB. Use the host
from [sites.csv](sites.csv) as the filename plus `.html`. For instance
`www.python.org.html` corresponds to the first row. Use the specified page
and language. Never include logins, personal data or secrets. Freeze one
task per source before testing. Choose a body element with an ID that
identifies the computed result when ready. Replace the example placeholders
in `plan.json` with the lowercase SHA-256 of the exact file bytes, the
element ID and the expected case-sensitive text.

```json
{
  "format": "dashdom-js-snapshots-v1",
  "tasks": [
    {"id": "www.python.org", "sha256": "<64 hex characters>",
     "target_id": "result", "expected": "<one reviewed answer>"}
  ]
}
```

```sh
python -B benchmarks/compat/js_snapshots.py --trusted-plan /private/plan.json \
  --dashdom target/debug/dashdom --browser firefox
```

The replay server permits inline scripts and blocks subresources and forms
through its existing content policy. Reference browsers intercept requests.
DashDOM requires loopback access. Only run trusted, reviewed inputs in an
isolated environment. The runner cannot establish provenance, authorization
or faithful capture. It checks the final text of self-contained pages and
does not exercise live servers, external scripts or interactive sessions.

The trusted plan report preserves all 100 manifest slots. Missing files,
changed hashes and unplanned hosts remain visible. A zero exit status
requires all **planned** checks to pass. `verified_by_all` counts cases
verified across all selected engines and is null without a reference.
Reports retain plan and content hashes, version information and outcome
codes. They omit HTML and expected text. Both modes give **zero** credit to
the public collection and cannot establish 90% website compatibility.

## Verify a user interaction on each page

[workflows.py](workflows.py) checks a transition in a live document.
The project demo fills the Spanish train booking form, confirms the seat
and checks a receipt with one submission. A second task uses a dynamically
created button to switch developer challenges and checks the new heading.
A third [template-based train list](../../tests/fixtures/template-list.html)
creates two buttons in a detached fragment. The check selects the second
train and verifies its time in the receipt.
Try it without a reference browser first, then add the reference flags.

```sh
python -B benchmarks/compat/workflows.py --project --dashdom target/debug/dashdom
python -B benchmarks/compat/workflows.py --project --dashdom target/debug/dashdom \
  --browser chrome --browser edge --browser firefox
```

For your own site evidence, use a **private folder** of authorized,
reviewed, self-contained UTF-8 copies from [the frozen site list](sites.csv).
Use the listed URL and language for each page. Each file must be at
most 2 MiB, named after its host with the suffix `.html`. Only use
trusted inline scripts, test values and buttons whose entire operation
stays in the current document. Never include secrets, logins or personal
information. DashDOM runs with loopback access, so isolate the worker and
disable outbound access at the OS level. Replay applies a restrictive
content policy and intercepts reference browser requests. It cannot
establish the safety or authenticity of a user-supplied copy.

Declare one action per host in `plan.json`. Substitute the URL, lowercase
SHA-256 of the exact HTML bytes, accessible control names and expected
states below. Omit `field` for a button-only task. A `null` initial state
means that the target element must be absent before the action.

```json
{
  "format": "dashdom-site-workflows-v1",
  "tasks": [{
    "url": "<exact URL from sites.csv>",
    "sha256": "<64 hex characters>",
    "field": {"name": "<textbox name>", "value": "<test value>"},
    "button": "<button name>",
    "target_id": "result",
    "before": "<one initial answer>",
    "after": "<one different final answer>"
  }]
}
```

Register the plan before evaluating an engine. Store the returned
`registration` hash independently, for example in a dated review record.
This fingerprint binds both the plan and corpus. For copies retained
from an approved first-attempt collection, optionally add `--first
PATH_TO_FIRST_JSON` to both commands. That binds the full fresh audit
and checks that each task uses the corresponding collected bytes.
The checked-in static reports contain hashes only. Registration does
not recover HTML, download pages or prove when the plan was written.

```sh
python -B benchmarks/compat/workflows.py --trusted-plan /private/plan.json --register
python -B benchmarks/compat/workflows.py --trusted-plan /private/plan.json \
  --registration "$REGISTRATION" --dashdom target/debug/dashdom \
  --browser chrome --browser edge --browser firefox --require-90
```

Each engine first reads the document with scripts off. The final answer
must be absent. In a fresh session with scripts on, the engine checks
the initial state, optionally fills a uniquely named textbox, clicks a
uniquely named button once, then waits up to four seconds for the final
text. The target must return exactly one matching value after whitespace
normalization. Each phase requires one HTTP request received by the
replay server. The report omits private text and field values.

The default exit status checks planned tasks. `--require-90` instead
requires DashDOM and **every** selected reference browser to pass the
same interactions on at least 90 distinct copies out of all 100 original
hosts. Missing, changed and unplanned pages earn no credit. This gate
requires at least one reference browser. DashDOM alone and the project
demo contribute zero verified site copies. Keep first attempts and
record any subsequent runs separately.

This is an offline measure of the supplied tasks. It does not establish
the broader live-site goal. External scripts, live server responses,
cross-page workflows, coverage of real users and provenance require
separate evidence.

## Compare engines

The optional Python Playwright package runs installed Chrome and Edge and
Playwright's Firefox. Supply `--chrome PATH` to override the Chrome binary.
Each additional browser gets a fresh context per case.

```sh
python -B benchmarks/compat/run.py --dashdom target/debug/dashdom \
  --browser chrome --browser edge --browser firefox
```

For Lightpanda add `--browser lightpanda --lightpanda-cdp ws://127.0.0.1:9222`.
Start a dedicated local CDP server separately. The adapter requires Playwright
CDP support for isolated contexts, routing and DOM queries. Unsupported
operations or an unavailable endpoint count as failures. No Lightpanda
installation or browser download is part of this runner.

## Opt into public collection

Only enable this mode where automated reads are permitted. Start small.
With `--live`, the default is the first three sites. Set `--limit 100`
to attempt the whole list. Select additional engines with the same flags as
above. Use the same invocation for a paired comparison.

```sh
python -B benchmarks/compat/run.py --dashdom target/debug/dashdom \
  --live --limit 3 --browser firefox
```

The collector fetches `robots.txt` and at most one public document per site
over HTTPS. It checks all DNS answers, connects to a checked numeric address
with hostname verification, sends no cookies and follows no redirects. It
waits at least two seconds between requests. Collection skips denied paths,
malformed patterns, long crawl delays, non-HTML responses and
errors. Missing robots files (HTTP 404 or 410) permit a page request.
The maximum sizes are 512 KiB for robots and 2 MiB for HTML.
The collector supports `*` and a final `$`, combines matching groups
and treats unrecognized delay instructions conservatively. The collector
and crawler each enforce their own rules. See [RFC 9309](https://www.rfc-editor.org/rfc/rfc9309).

## Compare frozen and reviewed site expectations

The [original manifest](sites.csv) stays unchanged. The separate
[v2 overlay](expectations-v2.csv) revises eleven expectations where all
four browsers missed the same result in the [previous static replay](../../docs/results/compat-windows/static-replay-2.json).
It can only change a selector and its expected text. The sites, languages
and retrieval policy stay fixed. See the [audit notes](../../docs/results/site-audit/).

```sh
python -B benchmarks/compat/run.py --dashdom target/release/dashdom \
  --live --reviewed --limit 100 --browser chrome --browser edge --browser firefox > paired.json
python -B benchmarks/compat/score.py paired.json
```

This mode carries forward the 27 previously unavailable sources without
contacting them. It tries the remaining 73 once each with fresh robots
checks. After local replay against the original expectation, any revised
expectation is evaluated independently on those same document bytes.
Unchanged expectations reuse the original result. `summary` always
describes v1 and `reviewed_summary` describes v2. The run exits 1 if
either version misses a case or a source is unavailable. Keep the JSON
even when the exit status is 1.

The offline scorer checks manifest digests, site order, exclusions,
per-browser outcomes and the two aggregates. It reports both success
among available documents and coverage of all 100 inputs. An engine
error on an available document counts as a failed check. Add
`--require-90 frozen` or `--require-90 reviewed` to the scorer to require
at least 90 successes **out of 100 selected pages**. This strict gate
cannot pass while 27 sources are unavailable. An increase from changing
expectations reflects the revised tests. Neither version measures general
website compatibility.

## Run a fresh first attempt

`--fresh` attempts each selected host once, including hosts that were
unavailable in an older run. Run this only where collection is permitted.
For a complete report, use the 100 fixed inputs with no retries. Both
sets of expectations and an additional selector share each response.
Every browser starts the additional check in a fresh local page.

```sh
python -B benchmarks/compat/run.py --dashdom target/release/dashdom \
  --live --fresh --limit 100 --browser chrome --browser edge --browser firefox > first.json
python -B benchmarks/compat/score.py first.json
python -B benchmarks/compat/score.py first.json --require-90 frozen
```

Keep the report when the first command exits 1. The scorer verifies all
100 IDs, manifest digests, availability, individual browser outcomes and
both summaries. It shows the shortfall to 90 successes and breaks down
DashDOM results by site group, requested language and original selector.
The document digest separates outcome changes on identical bytes from
changes on different responses. The frozen gate always counts all 100.

The extra selector is `title, h1, h2, nav a[href], form label, button, table th`.
The runner collapses whitespace in each of the first 100 strings, retains
up to 1,000 characters per string and hashes the ordered JSON array with
ASCII escapes and compact separators. It keeps case, duplicates and empty
matches. A page agrees only when all engines report identical hashes,
match counts and nonempty counts with at least one nonempty result.
The scorer identifies empty outputs, adapter errors, differences and
disagreements between reference browsers separately. This diagnostic
does not award extra website passes.

### Separate follow-up for interrupted collection

If collection was interrupted, preserve `first.json`. An optional new
collection can check just the hosts with a transport error before a page
request was possible. Run it once, with the same binary and browser flags,
after connectivity returns. Use a separate output path.

```sh
python -B benchmarks/compat/run.py --dashdom target/release/dashdom \
  --live --limit 100 --recover first.json --browser chrome --browser edge --browser firefox > recovery.json
python -B benchmarks/compat/score.py recovery.json --first first.json
```

The eligibility cutoff is strictly under one second. The collector waits
at least two seconds after the robots response before requesting HTML.
The follow-up excludes HTTP responses, known document-stage failures,
longer failures and any host with an original document. It stops after
three consecutive transport failures and lists unattempted hosts.
The scorer checks eligibility, order and a digest of the first report.
The follow-up cannot satisfy `--require-90`. Transport failures in new
runs record only a fixed phase and category, never exception messages.
See [the Windows results](../../docs/results/site-audit/v070.md).

## URL constructor tests

[Download the pinned WPT JSON file](https://raw.githubusercontent.com/web-platform-tests/wpt/5967c3ce7f835c31e52b70f2e44d758095873353/url/resources/urltestdata.json)
as `target/urltestdata.json`. The driver checks its SHA-256 before
reading the vectors. It runs the same constructor and field comparisons in
each engine. The URLs under test are parsed in memory and never requested.

```sh
python -B benchmarks/compat/wpt_urls.py target/urltestdata.json --dashdom target/release/dashdom \
  --browser chrome --browser edge --browser firefox --baseline docs/results/compat-windows/urls-current.json
```

The report identifies each failure by its zero-based index in the upstream
JSON array, including comment entries in the numbering. It records the first
mismatching field or a constructor error. Only objects count as tests.
Omit the reference flags to test just DashDOM. With a baseline, a new
failure returns a nonzero exit code. Without one, any DashDOM failure
does. This exercises the constructor vectors only. It does not run the
full Web Platform Tests suite.

## Interpret the site comparison

Each browser receives the same bytes at an ephemeral loopback URL. DashDOM
needs its private-network flag to read that local fixture. Public HTML runs
with scripts off and no form submissions. Playwright routing blocks outside
requests. This compares **static extraction**. It does not measure an
engine's access to the remote origin, live JavaScript compatibility or page
load speed on the public internet. No captured HTML is saved.

The JSON report includes engine versions, a corpus digest, selected and
unavailable counts, each document's SHA-256 digest, per-case outcomes and
elapsed milliseconds. The process returns 1 if any selected case failed or
was unavailable. Keep unavailable sources separate when calculating coverage.

A pass requires the expected normalized text among the first 100 selector
matches. The harness compares up to 1,000 characters of each match after
folding case and whitespace. Both adapters join text nodes with spaces and
skip nodes under `[hidden]`, `script`, `style`, `template` and `noscript`.
CSS visibility is outside this check. Investigate differences before labeling them
engine regressions. A content mismatch can also mean the website changed,
localized a page differently or returned an interstitial.

Collection time includes courtesy delays. Replay time includes one DashDOM
CLI launch per case or one new Playwright context in an already launched
browser. The pass-only medians are diagnostic. Do not infer engine speedups
from them. For controlled process and memory comparisons use the
[benchmark guide](../../docs/BENCHMARKS.md).
