# Crawl one site

Use a [source build](DEVELOPMENT.md). Choose an origin you are allowed to crawl.
The first command reads static HTML. The second runs page scripts and
collects the links they add.

```sh
dashdom crawl https://example.org/ --max-pages 5 --max-depth 1
dashdom crawl https://example.org/ --javascript --overview --idle-ms 250 --max-subrequests 12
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
| `--max-pages` | 10 | 1–100 document attempts per run, including redirects and failures |
| `--max-depth` | 2 | 0–10 link hops from the seed. Redirects keep their depth |
| `--concurrency` | 2 | 1–8 requests in flight, shared by documents and scripts |
| `--delay-ms` | 500 | 0–60000 ms between starts, including script requests |
| `--overview` | off | Add a bounded structured preview to each HTML result |
| `--javascript` | off | Use a fresh JavaScript tab for every HTML page |
| `--max-subrequests` | 32 | 0–128 script requests across the run. Requires `--javascript` |
| `--idle-ms` | 150 | 1–5000 ms of DOM and network quiet. Requires `--javascript` |
| `--wait-for` | unset | A CSS selector that must match on every HTML page. Requires `--javascript` |

## JavaScript and extraction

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

## Save work and continue

Pass a **new directory** under an existing writable parent. The following
commands stop after the seed, then resume from the completed first batch.
Replace the example URL with the same authorized seed in both commands.

```sh
dashdom crawl https://example.org/ --max-pages 1 --checkpoint run-one
dashdom crawl https://example.org/ --resume run-one/batch-001.json --checkpoint run-two
```

Each completed batch creates a new `batch-NNN.json` file. The number counts
destinations removed from the queue. Files are never overwritten. Use
`progress.last_checkpoint` and `progress.pending` to decide where to restart.
After an interruption pick the latest complete file. A partial final write
leaves earlier files intact. An interrupted batch may repeat its GETs.
No file is written if the seed is denied or no work remains on entry.

Keep the seed, depth and JavaScript mode the same. Every resume reads
robots rules again. It skips completed destinations, including previous
failures. The combined queue holds at most 100 distinct URLs across all
batches. Each invocation gets fresh page and script request budgets. The
report covers only that invocation. Add `--checkpoint NEW_DIR` when resuming
to save more progress.

Queue files store plaintext URL paths, the seed, pending depths, completed
destinations, a format version and the JavaScript and depth settings.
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
finish without another request for the first document.

## Rust API

`dashdom::crawl::crawl` keeps the static defaults. Use `crawl_with` and
`CrawlSettings` to opt in to script execution, overviews and queue files.

```rust
use dashdom::{
    crawl::{crawl_with, CrawlOptions, CrawlSettings, ScriptOptions},
    security::NetworkPolicy,
};

async fn read_site(seed: &str) -> Result<(), dashdom::browser::BrowserError> {
    let settings = CrawlSettings {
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
