# Crawl one site

This guide covers the [v2.1.0 release](INSTALL.md).
Check `dashdom crawl --help` for the options in your installation.
The three examples below also work with v1.4.0.
Choose an origin you are allowed to crawl.
The first command reads static HTML. The second runs page scripts and
collects the links they add.

```sh
dashdom crawl https://example.org/ --max-pages 5 --max-depth 1
dashdom crawl https://example.org/ --javascript --overview --idle-ms 250 --max-subrequests 12
dashdom crawl https://example.org/ --javascript --language fr-CA --extract "main h2" --limit 5 --compare-static
```

Each run reads `robots.txt`, checks the seed and every discovered destination,
and follows links only on the original scheme, host and port. Requests share
one start interval and a concurrency limit. A longer robots delay takes
precedence. Redirects count as separate requests. Fragment-only variations
of a link share one destination. Links marked `nofollow` and links in
templates are ignored. Each HTML page contributes at most 256 candidates.
See [crawler rules](SPEC.md#static-crawling-source-build) for robots behavior.

For several independent sites, the optional
[Python batch scheduler](../integrations/clients/CRAWL_POOL.md) starts a
separate static crawler for each HTTPS origin. Set a shared page budget
and a limit per domain. A resumed batch starts only untouched sites.
Resume an interrupted site separately from its own checkpoint.

| Option | Default | Accepted values |
| --- | --- | --- |
| `--max-pages` | 10 | 1–100 document attempts per run, including redirects, failures and retries |
| `--retries` | 0 | 0–3 extra attempts per document URL for transient GET failures |
| `--max-depth` | 2 | 0–10 link hops from the seed. Redirects keep their depth |
| `--path-prefix PATH` | unset | Limit requests to a case-sensitive path and its descendants |
| `--sitemaps` | off | Discover depth-one pages from robots.txt. Requires depth 1 or greater and permits up to eight extra sitemap GETs |
| `--pagination` | off | Prioritize explicit `rel=next` links from the same origin |
| `--canonical` | off | Consider one unambiguous same-origin canonical URL after ordinary links |
| `--concurrency` | 2 | 1–8 requests in flight, shared by documents and scripts |
| `--deduplicate` | on | Explicitly request URL deduplication after fragment removal |
| `--respect-robots` | on | Explicitly request the built-in rules. There is no bypass |
| `--require-robots` | off | Stop for a missing robots file, including 404 and 410 |
| `--adaptive` | off | Slow all subsequent requests after HTTP 429 or 503 |
| `--delay-ms` | 500 | 0–60000 ms between starts, including script requests |
| `--overview` | off | Add a bounded structured preview to each HTML result |
| `--structured` | off | Read articles, tables, JSON and JSON-LD from the current document |
| `--schema` | unset | Validate the extracted object using one trusted local schema file. Requires `--structured` |
| `--language` | en | Use a language tag for requests and `navigator.language` |
| `--extract` | unset | Return the text of each CSS match in document order |
| `--limit` | 100 | Return 1–100 matches per page. Requires `--extract` |
| `--compare-static` | off | Add a before-script control. Requires `--extract` and `--javascript` |
| `--observe-button NAME` | unset | Observe [one reviewed button](#one-reviewed-button-source-build) on a single document. Requires `--compare-static` and an explicit `--max-subrequests` |
| `--expect-before TEXT`, `--expect-absent` | unset | Require one matching text or no matching element before the click. Choose exactly one with `--observe-button` |
| `--recover-scripts` | off | Allow [partial reads](#partial-reads) after certain script or startup listener failures. Requires `--javascript` |
| `--javascript` | off | Use a fresh JavaScript tab for every HTML page |
| `--max-scripts` | 64 | 1–256 [script slots per page](#script-count-per-page). Requires `--javascript`. Incompatible with `--observe-button` |
| `--max-subrequests` | 32 | 0–128 script requests across the run. Requires `--javascript` |
| `--idle-ms` | 150 | 1–5000 ms of DOM and network quiet. Requires `--javascript` |
| `--wait-for` | unset | A CSS selector that must match on every HTML page. Requires `--javascript` |
| `--output` | unset | New directory for page records and version 3 or 4 checkpoints. Replaces `--checkpoint` |
| `--format` | jsonl | `jsonl`, `csv` or `markdown`. Requires `--output` |
| `--fingerprints` | off | Compare successfully extracted pages and save a manifest. Requires `--output` |
| `--incremental PREVIOUS` | unset | Compare against a previous `fingerprints.json`. Implies `--fingerprints` |
| `--changed-only` | off | Omit unchanged pages from the export. Requires `--incremental` |

## Limit requests to one path

```sh
dashdom crawl https://example.org/docs/start --path-prefix /docs --max-pages 5
```

`/docs` and `/docs/` both include `/docs`, `/docs/guide` and `/docs?page=2`.
They exclude `/docs2` and `/Docs`. DashDOM resolves URLs before comparing path
segments. Queries do not affect this comparison. Resumable crawls still
skip URLs with queries. Use an absolute path without a query, fragment,
dot segments or repeated slashes. Escaped unreserved bytes match literal
characters. Paths with malformed escapes, encoded slashes, backslashes
or encoded percent signs are excluded.

The seed must match before any request. The initial `/robots.txt` GET is
the sole exception. A robots redirect outside the path stops the crawl.
Document and script requests, sitemap files and all redirects stay within
the path and the original scheme, host and port. Existing robots rules
still apply. `skipped_by_prefix` counts excluded same-origin candidates
separately from robots denials. Repeat the same normalized prefix when
resuming or comparing fingerprints.

The prefix applies to the resolved URL path that DashDOM sends. A server
can still rewrite that path internally. Keep the same origin and prefix
when comparing runs.

## Export a resumable crawl

[![The first two records survive an interruption and only the pending page needs a new document request](../assets/crawl-recovery.svg)](ARCHITECTURE.md#how-the-crawler-resumes)

Choose a private directory that does not yet exist. The first command
saves the seed outcome and its pending links. The second command copies
only the verified output prefix and continues in a fresh directory.

```sh
dashdom crawl https://example.org/ --output first --format csv --max-pages 1
dashdom crawl https://example.org/ --output continued --format csv --resume first/batch-001.json
```

| Format | File | Contents |
| --- | --- | --- |
| `jsonl` | `pages.jsonl` | One JSON object per final page, including requested structured fields |
| `csv` | `pages.csv` | Fixed header, quoted text and JSON inside structured cells. Formula-like text receives a protective prefix |
| `markdown` | `pages.md` | One readable section per page with page-supplied markup escaped |

The ordinary JSON response on stdout describes the current invocation.
The file contains final outcomes in discovery order across all resumed
runs. An attempt that will be retried stays in the JSON report only.
A final failure gets one record. Page previews and extraction limits still
apply. Use JSONL when exact strings matter. Treat exported content as
untrusted and use a text import mode when opening CSV in a spreadsheet.

Each new record is flushed and synchronized before committing the matching
queue file. The record limit is 8 MiB and the output file limit is 128 MiB.
A version 3 checkpoint records the format, number of committed records,
byte length and SHA-256 of the saved prefix. Resume needs that file beside
its checkpoint. It rejects a short, changed or incompatible prefix before
making requests. An interrupted write can leave a partial tail. Select
the last complete checkpoint and keep the original directory intact.
The new run ignores the tail. Previously uncommitted GETs can repeat.

Keep the seed, depth, retry count, pagination, canonical links, extraction,
language, JavaScript and format settings unchanged. Query URLs are excluded
as in other resumable crawls. Keep page records private even when their
URLs are redacted.
Only use checkpoints you trust. A digest can detect accidental damage
and cannot authenticate someone else's files.

## Compare two crawls

Use the same authorized seed and reading settings in each run. Start with a
baseline and wait for `progress.pending` to reach zero. If a page budget
interrupts the crawl, resume into a fresh directory first.

```sh
dashdom crawl https://example.org/ --output monday --fingerprints
dashdom crawl https://example.org/ --output tuesday --incremental monday/fingerprints.json --changed-only
```

The crawler still fetches every eligible page and follows links from
unchanged documents. An unchanged index can reveal a new destination.
`--changed-only` filters just the output file. The ordinary JSON report
keeps all outcomes for the invocation. Redirects and terminal errors remain
in the file without fingerprints. A scheduled retry never contributes a
fingerprint. The crawler makes no claim about pages that disappeared.

Each successfully fingerprinted page includes `fingerprint.sha256` and
`fingerprint.change`. A URL missing from the previous successful pages is
`new`. A matching URL is `changed` or `unchanged`. `duplicate_of` identifies
the first URL with matching content in this traversal, including a page
omitted from the export. CSV adds `sha256`, `change` and `duplicate_of`.
Markdown shows these details under each page. The top-level `fingerprints`
counts cover the whole output, including a restored prefix. Duplicate
counts overlap the change categories.

For ordinary HTML the SHA-256 input is the snapshot title (up to 512 characters, prefixed
with its UTF-8 byte length as an eight-byte big-endian integer) and the
full normalized UTF-8 body used by the text reader. It covers changes past
the 4,000-character preview and uses the ready DOM when scripts run.
Markup, link targets, hidden body content and input values are excluded.
Changes confined to metadata, CSS, attributes or extracted fields can
therefore leave the fingerprint unchanged.

When the queue empties, `fingerprints.json` stores hashes of the seed
and reading settings, URLs and successful page content. This manifest is
limited to 32 KiB and 100 distinct page entries. Completion applies to
the bounded queue. Review `truncated` and errors before reusing a baseline.
Keep manifests private and use only trusted files. Digests can reveal
whether specific known content was present.

Version 4 checkpoints retain the ordered fingerprints and the count of
exported records separately. Repeat the same options on resume, including
the original baseline bytes and `--changed-only` if used. Only the final
output directory contains the completed manifest. To test interruptions
locally, run `python -B scripts/check_crawl_exports.py target/release/dashdom --deltas`.

### Combining incremental and structured reads

When both are enabled, fingerprints include the sanitized structured
data. A price change in JSON-LD can appear in a changed-only export
without any change to the visible text. Plain JSON responses use the
same projection without an HTML component. Truncated, malformed and
schema-invalid structured results remain in the output and receive no
digest. On resume, use the same schema file contents and extraction mode.

## Pagination and canonical links

Use either option independently. Both work on static HTML and on the
ready DOM with `--javascript`.

```sh
dashdom crawl https://example.org/ --pagination --canonical --max-depth 2
```

`--pagination` queues `<link rel="next">` and `<a rel="next">` destinations
in document order before a page's ordinary anchors. It never clicks buttons
or guesses page numbers. By default an anchor marked `next` keeps its usual
place among the anchors and a `link` element adds no destination.

`--canonical` can append one destination from `<link rel="canonical">`
after the anchors. Eligible declarations must agree after URL resolution
and fragment removal. Invalid, off-origin or conflicting declarations
prevent this addition. A canonical hint never replaces a requested URL
or merges different pages. Exact duplicate destinations share a queue entry.

The crawler checks up to 16 matching elements separately from the first
256 anchors. Extra matches mark the report `truncated` and prevent adding
a canonical hint. The final limit stays at 256 candidates per page.
The same origin, `nofollow`, template, robots, depth and page limits apply.
Ordinary runs request the original query even when the report redacts it.
Resumable runs skip query URLs and require the same two option settings on
`--resume`, including exports.

## Sitemap discovery

Use `--sitemaps` on the **first run** to include pages listed in sitemaps.
These commands assume the seed returns HTML without a redirect.

```sh
dashdom crawl https://example.org/ --sitemaps --max-pages 1 --checkpoint first
dashdom crawl https://example.org/ --resume first/batch-001.json
```

After the first successful depth-zero HTML read, the crawler queues ordinary
links before sitemap pages. Both enter the same depth-one queue. Only
absolute `Sitemap` declarations in `robots.txt` start discovery. There is
no automatic request for `/sitemap.xml`. Map requests share the crawler's
origin, robots, timing and concurrency rules. The crawler considers up to
32 declarations and follows up to two index edges. Each map request and
redirect hop uses one of eight additional GETs. Discovered pages still
consume the normal page budget. Discovery stops when the frontier fills.

Maps must be uncompressed UTF-8 XML, at most 512 KiB and 256 locations
per file. If supplied, the media type must be `application/xml` or
`text/xml`. The reader accepts XML 1.0 with ASCII qualified names, the
standard sitemap 0.9 namespace or no namespace, and the five predefined
and numeric XML references. DTDs and external entities are unsupported.
A malformed map contributes no partial results. Check the optional
`sitemaps` report for `requests`, `indexes`, `urlsets`, `pages_queued`,
`blocked_by_robots`, `rejected`, `failed` and `truncated`. The usual
`blocked` counter covers page URLs denied by robots.

The seed checkpoint saves accepted page destinations together. Resume
without `--sitemaps` after that checkpoint. The crawler rechecks robots
and continues the saved queue without loading the maps again. Adding
`--sitemaps` after depth zero is complete is rejected. If the saved queue
still starts with a pending seed retry or redirect at depth zero, repeat
`--sitemaps` to enable discovery when that document succeeds. Version
1 and 2 checkpoints retain no map settings. As with page requests,
uncommitted sitemap GETs may repeat after an interruption. Query links
remain excluded from checkpoint files.

## JavaScript and extraction

With `--extract`, read `pages[].texts` after the readiness check. An empty
array means no matches. A failed read has an error and no result array.
The optional `control.texts` comes from the same response before script
execution, without another page fetch. The crawler retains this control if
script initialization or the subsequent wait fails. `control.initialized`
tracks initialization and `control.script_candidates` counts eligible
script elements up to the first excess candidate. Neither field proves
that a script changed the document.

The crawler honors the longer of the requested delay, applicable
`Crawl-delay` and `Request-rate` intervals. For example, `Request-rate: 3/10`
requires at least 3,334 ms between starts. An unsupported rate or one that
requires more than 60 seconds between requests stops the crawl.

### Script count per page

Use `--max-scripts` to change how many scripts a document can load while
keeping the network budget fixed. For example, this command allows 96 script
slots per page and eight script or data requests across the entire crawl.

```sh
dashdom crawl https://example.org/ --javascript --max-scripts 96 \
  --max-subrequests 8 --extract main --compare-static
```

Each page starts with a fresh limit. Eligible classic and module scripts
and inline import maps count during the initial scan. Template contents,
data blocks, `nomodule` classic scripts and tags excluded by the document's
content policy do not count. The scan stops at the first excess candidate,
before any script GET for that page. With the example above, a
`control.script_candidates` value of 97 means **at least 97**. Expect
`control.initialized: false`, `error: "javascript"` and no settled `texts`.
Recovery cannot turn this failure into a partial read.

The initial count excludes dependencies discovered later. New static and
dynamic imports and inserted external classic scripts share the page's
slots. Reusing a linked module costs no additional slot. If a required
static import exceeds the limit, initialization fails. For example, two
inline modules that both import the same external dependency need three
slots even though the HTML control reports two candidates. An excess
`import()` rejects its promise and an inserted classic script receives
`error`. The page can handle either of those last two failures.

The `javascript` report includes `max_scripts` only for a nondefault limit.
`javascript.over_budget` counts excess request attempts. Raising the script
count leaves the 8 MiB source budget, execution deadlines, request policy
and exception limit unchanged. A larger count can still increase CPU and
memory use.

### One reviewed button (source build)

Use this opt-in mode for an authorized local state change such as
revealing a timetable. The ordinary crawler never operates controls.
The [offline test](../benchmarks/compat/test_button_observation.py) hosts
its own fixture. For a separately reviewed page, adapt this example.

```sh
dashdom crawl "$REVIEWED_URL" --max-pages 1 --max-depth 0 --concurrency 1 \
  --delay-ms 2000 --javascript --max-subrequests 0 --idle-ms 300 \
  --compare-static --extract 'body #departure:not(title)' --limit 100 \
  --observe-button 'Show departures' --expect-before 'Choose'
```

Start from one direct URL without a query or fragment. Keep the single-page,
depth and concurrency settings shown above. Allow at least 2,000 ms between
starts. Set `--max-subrequests` to the **exact** number of script and data
GETs expected before activation (0 to 8, including redirect hops). Each
request must finish successfully. Set `--idle-ms` to 300–5,000 for both
the initial read and the post-click wait.

Keep the extraction limit at 100. The selector must match exactly one
element with the expected text after whitespace normalization, or no
element when using `--expect-absent`. The latter covers content inserted
on demand. Choose a visible, enabled HTML `<button type="button">` with
a unique accessible name, outside forms and links, without form overrides.

DashDOM closes network access for this page before dispatching one click.
A new request attempt, a second click, a popup, a form submission or a
route change invalidates the observation. This mode excludes retries,
checkpoints, exports, script recovery, additional discovery, structured
extraction and selector waits. Omit `--max-scripts` even for the default
of 64.

On success, `observation.initial` contains the pre-click extraction,
`observation.clicks` is 1 and `observation.network_sealed` is true.
Read the final answer from `pages[0].texts` and the original HTML control
from `pages[0].control.texts`. A failed attempt supplies no observation.
Check for page errors and a null observation even when the process exits
successfully. Raw CLI output can contain page text. The
[study collector](../benchmarks/compat/COLLECT_ROSTER.md) verifies the
answer externally and saves only digests and bounded metadata.

### Partial reads

Crawling normally stops processing a page when an initial script fails.
Use recovery when a partial answer is useful. For example, a missing
analytics module can leave an independent article loader free to run.

```sh
dashdom crawl https://example.org/ --javascript --extract h1 --compare-static --recover-scripts
```

Check `pages[].error`, `pages[].script_issues`, `truncated` and the request
counters before using the answer. Treat any positive issue count as a
partial read. The extracted text can be stale or incomplete.

| Counter | What it counts |
| --- | --- |
| `blocked_sources` | Script loads refused by the origin, document, robots or request policy |
| `failed_sources` | Missing or failed script loads, including a dynamically inserted classic script that reports a load error |
| `exceptions` | Recovered classic script exceptions, module evaluation rejections, startup listener errors and eligible timer, frame or idle callback errors |

In development, when combining `--recover-scripts` and `--compare-static`,
these counters also cover Fetch and XHR data sources. A refused request
increments `blocked_sources`. A transport failure or HTTP status of 400
or higher increments `failed_sources`, even if page code handles the error.
The same comparison counts a denied dynamic `import()` as blocked and a
failed load, link or module evaluation as failed. An import that rejects
after top-level `await` counts when it settles. Catching the rejection
can still display a fallback, so a matching result alone is inconclusive.
Excluding one or more initial scripts by document policy adds one blocked
source. The page's unhandled promise rejections still pending at the
comparison read contribute to the exception count, up to 64 total.
A catch registered before the read removes that rejection from the count.
Exceptions in MutationObserver callbacks, custom element reactions and
IndexedDB event handlers also count, even if the callback has already
written the expected text. These isolated exceptions and pending promise
rejections contribute only to the reported total. They consume none of
the recovery budget and the comparison retains no thrown values.
Worker realms remain separate. The comparison records a denied worker
script or EventSource request as blocked. A failed worker load, execution
failure or failed event stream counts as a failed source when delivered
to the page, even if its error handler displays the expected value.
A clean end of stream also fires `onerror` but contributes no failure.
Closing a stream or terminating a worker before error delivery cancels
the read. Any recorded issue is inconclusive for deciding whether the
selected result needs JavaScript. v2.1.1 predates these changes.

For a missing or denied static import, DashDOM skips the entire dependent
module script. Three module tags sharing one missing file can count as
three failures with one GET. A failed dependency never supplies empty
exports. Outside comparison mode, tags excluded by document policy
before loading are outside these counters. Source counts saturate at
64 per category.

With recovery enabled, a module that loads and links successfully can
still throw during evaluation. DashDOM counts an eligible rejection once
when that module's evaluation settles, even after a top-level `await`.
An independent module can still supply the requested text. Changes made
before the throw remain visible. Recovery neither restarts the failed
module nor rolls back its changes.

During browser-generated `readystatechange`, `DOMContentLoaded`, `load`
and `pageshow`, a failing listener can leave later handlers free to run.
Listener order, one-shot removal and propagation rules still apply.

In the development build, an ordinary error thrown directly from a
`setTimeout`, `setInterval`, `requestAnimationFrame` or `requestIdleCallback`
callback can also leave the page readable. Each recovered error counts
once. Pending microtasks and later callbacks still run. An interval
keeps ticking until cleared or the page reaches a limit. A
[jQuery ready handler](results/jquery/#independent-ready-handlers)
can therefore supply text even when another handler fails. Treat that
answer as partial. These callbacks follow the module error rules below.
Errors from a synthetic event listener inside the callback stay fatal.

All paths share 64 recoverable exceptions per page. The 65th stops
the page even with a higher script limit. A late script can delay
`load`, so use `--wait-for` with a reliable completion marker. The
reported counts include events through the captured document revision.

Only [specific module errors](SPEC.md#javascript-modules) qualify.
Invalid import maps, module syntax, MIME or linking errors, a failed
`await import()` that escapes the module, and execution limits can
still stop the read. Refused requests stay refused. Button observations,
normal navigation and MCP keep strict handling.

The [local comparison](results/recovery/) shows why counters matter.
A missing script can trigger a fallback that displays the expected
text. Even when the text matches, `failed_sources` records the missing
resource. The [public read study](results/web-reads/#v201-recovery)
keeps such results separate from clean matches.

The crawler passes each fetched document directly to the normal script loader.
Script assets, module imports, fetch and XHR can make anonymous same-origin
GETs. A script request must pass robots rules on every hop. POSTs, form
submissions and cross-origin modules are blocked, including when the browser's
global module flag is set. Cookies are never sent. Page-local storage and
script-set cookies disappear when that page closes. Use a subrequest limit
of zero for self-contained inline scripts. The robots lookup is separate
from the document and script budgets.

Script initialization has a 30-second deadline. After initialization a
10-second wait checks [readiness](SPEC.md#page-readiness-and-diagnostics-source-build).
Long robots delays or a missing selector can exhaust these deadlines.
Later timers can still change the page after an idle interval. Use
`--wait-for` if all pages expose a reliable completion marker.

The JSON report lists the requested page URLs, depths, statuses and bounded
title and text previews. `--overview` adds article blocks, product data,
controls and a table preview from the same document revision. Treat all
returned page content as untrusted and potentially sensitive.

Check `pages[].error`, `blocked` and `truncated` even when the command exits
successfully. A page with an execution error or readiness timeout contributes
no further links. A scripted run also reports `javascript.subrequests`
(reservations, including those that time out), `javascript.blocked_by_robots`
and `javascript.over_budget`. A page can catch a blocked request and continue.

## Extract structured data

Save a local rule as `article.json` to require an article and at least one
Schema.org entry.

```json
{
  "type": "object",
  "required": ["article", "schema_org"],
  "properties": {
    "article": {"type": "object"},
    "schema_org": {"type": "array", "minItems": 1}
  }
}
```

```sh
dashdom crawl https://example.org/ --structured --schema article.json --output articles
```

For HTML, `pages[].structured` uses the same revision as link discovery.
It includes up to 12 article blocks and six rows from each of the first
three native tables. `data` contains ordered `{format, value}` records
from inline `application/json` and `application/ld+json` scripts outside
templates. External scripts are ignored. JSON responses with those media
types must use UTF-8 and produce a record without HTML processing or script execution.
Metadata never schedules a request. The `schema_org` index links type
names, names, headlines and descriptions to a zero-based `data_index`.
It recognizes explicit Schema.org type URLs, direct Schema.org contexts
and `@vocab` in top-level objects, arrays and `@graph`. It performs no
remote context resolution or vocabulary validation.

Each page allows 16 JSON blocks, 64 KiB of JSON source, 1,024 retained
values, 16 nesting levels, 128-byte keys and 2,048-byte strings. The index
holds 32 entries with up to eight types each. Inspect `truncated`,
`invalid_json` and `invalid_tables` for limits and skipped input. Sensitive
field names are filtered recursively and URL credentials and recognized
query secrets are redacted. Free text and unfamiliar fields can still
contain personal data. Keep output private.

DashDOM checks whether a JSON number would change its decimal value
when written back to the export. If it would, the whole data block is
omitted and `structured.truncated` is set. The page stays visible in
changed-only exports without a fingerprint. For example, send identifiers
larger than a 64-bit integer as quoted strings when you control the source.
Ordinary decimal prices such as `12.30` can be written as `12.3`.

The optional schema checks the redacted `structured` object before
`schema_valid` is added. A mismatch sets that field to `false` and keeps
the page. The supported JSON Schema subset requires a root object rule
and an explicit `type` on each rule. Objects support `required` and
`properties`. Arrays support `items`, `minItems` and `maxItems` from
0 to 1,024. Other types are `string`, `boolean`, `integer`, `number` and
`null`. Use up to 64 rules, 64 required names per object and 16 nesting
levels in a regular local file of at most 8 KiB. Unsupported keywords
such as `$ref` fail before network access. Resume requires the same mode
and identical schema bytes. Checkpoints store only a fingerprint of the
extraction settings. JSONL retains the full projection, CSV adds one
`structured` column, and Markdown escapes page-supplied content.

## Retry transient document failures

```sh
dashdom crawl https://example.org/ --max-pages 20 --retries 2
```

Each retry spends one of the 20 document attempts in this example. The
crawler retries only timeouts before document response headers and HTTP
408, 429, 500, 502, 503 or 504. Robots lookups, script requests, page execution
and readiness waits get no retries. Other same-depth pages already queued
go first. Retries wait at least 250, 500 and 1000 ms respectively and share
the normal request spacing, robots policy and concurrency limit.

A numeric `Retry-After` of up to 60 seconds can extend the wait. A longer
delay, an HTTP date, multiple values or malformed input stops retries for
that URL. See [HTTP Retry-After](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3).

`pages` contains one final outcome per finished destination. When a failure
goes back on the queue, its record appears separately in `retry_failures`.
Later attempts include the one-based `attempt` number. Add the lengths of
the two lists to count document attempts in this invocation. If the page
budget runs out with a retry pending, `truncated` is true. Save a checkpoint
to retain the outstanding work.

## Save work and continue

Pass a **new directory** under an existing writable parent. The following
commands stop after the seed, then resume from that checkpoint.
Replace the example URL with the same authorized seed in both commands.

```sh
dashdom crawl https://example.org/ --max-pages 1 --checkpoint run-one
dashdom crawl https://example.org/ --resume run-one/batch-001.json --checkpoint run-two
```

Each committed document attempt creates a new `batch-NNN.json` file. The
number counts destinations removed from the queue plus retries scheduled.
Files are never overwritten. Use
`progress.last_checkpoint` and `progress.pending` to decide where to restart.
After an interruption pick the latest complete file. A partial final write
leaves earlier files intact. Concurrent results are saved in discovery order.
If the first page finishes while the second is loading, its progress is
already saved. Uncommitted GETs may repeat, including a page that finished
before an earlier sibling. A resumed retry waits its full delay again.
No new batch checkpoint is written if the seed is denied or no work
remains. The output directory can still contain an empty export, a header
or the restored prefix. A completed queue can write its fingerprint manifest.

Keep the seed, depth, pagination, canonical links, JavaScript mode, adaptive pacing and retry
limit the same. Repeat `--require-robots` if set. Repeat any nondefault
`--max-scripts` value as well. Exports and fingerprint comparisons check
the effective script limit. A queue-only checkpoint records whether
JavaScript is enabled and leaves the script limit to the caller.
Every resume reads robots rules again. It skips completed
destinations, including final
failures. Retry counts survive a restart. Version 1 files use the default
of zero retries. The combined queue holds at most 100 distinct URLs across all
batches. Each invocation gets fresh page and script request budgets. The
report covers only that invocation. Add `--checkpoint NEW_DIR` when resuming
to save more progress.

Queue files store plaintext URL paths, the seed, pending depths, completed
destinations, a format version and the JavaScript and depth settings.
Version 2 adds the retry limit, count and pending attempt numbers and delays.
Use only trusted files and avoid paths containing secrets. Checkpoints
exclude page content, cookies, Web Storage and form values. When either
checkpoint option is present, the seed must be query-free and discovered
URLs with queries are skipped. Review `progress.skipped_queries`. Ordinary
crawls without checkpoints can follow query links.

## Verify on a local site

The [v1.4 development checks](results/engine-1638528/) record the page
order and text seen by each client, plus the request counts for each
interrupted export. Check the saved reports locally with
`python -B scripts/check_crawl_reports.py docs/results/engine-1638528`.

Compare static and scripted text and the order of eight local pages with
Chrome, Edge and Firefox. Use Python 3.11 or newer, Playwright 1.66.1
and the matching browsers. Pass `--chrome PATH` to use a local Chrome binary.

```sh
python -B scripts/check_crawl_reference.py target/release/dashdom --browser chrome --browser edge --browser firefox --output paired.json
```

Each browser resolves the links in its live DOM. The test harness applies
the same discovery order and robots rules to those links. The checker
compares every client with a fixed expected result. Only the native run
checks DashDOM's redacted URLs. Omit the browser flags for a native check.

Run `python -B scripts/check_crawl.py target/release/dashdom` after building.
The test starts an isolated server, compares a static page to its scripted
version, checks the exact requests and saves one pending link. A new
process resumes that link and imports a JavaScript module. The test
requires the original checkpoint to remain unchanged and the queue to
finish without another request for the first document. A separate pair of
runs saves a retry after HTTP 503 and finishes on the second attempt.

## Rust API

`dashdom::crawl::crawl` keeps the static defaults. Use `crawl_with` and
`CrawlSettings` to opt in to retries, script execution, overviews and queue files.

```rust
use dashdom::{
    crawl::{crawl_with, CrawlOptions, CrawlSettings, ScriptOptions},
    security::NetworkPolicy,
};

async fn read_site(seed: &str) -> Result<(), dashdom::browser::BrowserError> {
    let settings = CrawlSettings {
        retries: 2,
        javascript: Some(ScriptOptions::default()),
        overview: true,
        ..Default::default()
    };
    let report = crawl_with(seed, NetworkPolicy::new(false), CrawlOptions::default(), settings).await?;
    for page in report.pages {
        println!("{} {:?}", page.url, page.error);
    }
    Ok(())
}
```

## Adaptive pacing

Run `dashdom crawl https://example.org/ --adaptive --require-robots` to
require an explicit robots response and react to a busy site. The base
interval remains the larger of the CLI delay and the robots rules.
HTTP 429 and 503 add a shared pause starting at 250 ms. Repeated busy
responses double the penalty up to eight seconds. Successful responses
halve the penalty until it clears. A numeric `Retry-After` of up to
60 seconds can extend the pause. A longer, ambiguous or unsupported
value stops the adaptive crawl. In that case, check the site policy
and wait before starting another run.

This affects future starts for documents, sitemap files and scripts.
Already active requests can finish. The `pacing` report counts slowdowns
and the longest requested pause. Use the same `--adaptive` setting on
resume. Checkpoints save the remaining wait and current penalty.
The full saved delay applies before the new robots request.
