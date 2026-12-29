# Crawl one site

Use a [source build](DEVELOPMENT.md). Choose an origin you are allowed to crawl.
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

| Option | Default | Accepted values |
| --- | --- | --- |
| `--max-pages` | 10 | 1–100 document attempts per run, including redirects, failures and retries |
| `--retries` | 0 | 0–3 extra attempts per document URL for transient GET failures |
| `--max-depth` | 2 | 0–10 link hops from the seed. Redirects keep their depth |
| `--concurrency` | 2 | 1–8 requests in flight, shared by documents and scripts |
| `--delay-ms` | 500 | 0–60000 ms between starts, including script requests |
| `--overview` | off | Add a bounded structured preview to each HTML result |
| `--language` | en | Use a language tag for requests and `navigator.language` |
| `--extract` | unset | Return the text of each CSS match in document order |
| `--limit` | 100 | Return 1–100 matches per page. Requires `--extract` |
| `--compare-static` | off | Add a before-script control. Requires `--extract` and `--javascript` |
| `--recover-scripts` | off | Continue a partial read after certain classic scripts fail. Requires `--javascript` |
| `--javascript` | off | Use a fresh JavaScript tab for every HTML page |
| `--max-subrequests` | 32 | 0–128 script requests across the run. Requires `--javascript` |
| `--idle-ms` | 150 | 1–5000 ms of DOM and network quiet. Requires `--javascript` |
| `--wait-for` | unset | A CSS selector that must match on every HTML page. Requires `--javascript` |

## JavaScript and extraction

With `--extract`, read `pages[].texts` after the readiness check. An empty
array means no matches. A failed read has an error and no result array.
The optional `control.texts` comes from the same response before script
execution, without another page fetch. The crawler retains this control if
script initialization or the subsequent wait fails. `control.initialized`
tracks initialization and `control.script_candidates` counts eligible
script elements. Neither field proves that a script changed the document.

The crawler honors the longer of the requested delay, applicable
`Crawl-delay` and `Request-rate` intervals. For example, `Request-rate: 3/10`
requires at least 3,334 ms between starts. An unsupported rate or one that
requires more than 60 seconds between requests stops the crawl.

### Partial reads

Crawling normally stops processing a page when an initial script fails.
If you need to read the rest of a document despite a missing or blocked
classic script, opt in to recovery.

```sh
dashdom crawl https://example.org/ --javascript --extract h1 --compare-static --recover-scripts
```

Inspect `pages[].script_issues` before using a partial result. The
`blocked_sources`, `failed_sources` and `exceptions` counters describe
policy refusals, load errors and recoverable classic script exceptions
during initialization. Check the page error, robots and request counters
too. A recovered page can have stale or incomplete content. This option
does not enable new origins, retry refused requests, expand budgets or
ignore module and runtime failures. Normal navigation and MCP stay strict.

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
No file is written if the seed is denied or no work remains on entry.

Keep the seed, depth, JavaScript mode and retry limit the same. Every resume
reads robots rules again. It skips completed destinations, including final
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
