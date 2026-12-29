# Crawl independent sites in parallel

Use [crawl_pool.py](crawl_pool.py) with Python 3.11 or later, the matching
source checkout and a trusted DashDOM binary. Each site gets a fresh native
[static crawler](../../docs/CRAWLING.md) and its own JSONL export and queue
checkpoints. Use [ReadPool](READ_POOL.md) for independent page reads through
MCP.

## Plan a batch offline

Create a UTF-8 CSV file named `sites.csv`. Replace these examples with sites
you have permission to crawl.

```csv
domain,url
example.org,https://docs.example.org/guides/
example.org,https://api.example.org/reference/
example.net,https://example.net/
```

Run this check from the repository root. It prints limits without contacting
sites or starting workers.

```sh
python -B integrations/clients/crawl_pool.py sites.csv --workers 2 --per-domain 1
```

A domain groups sites for scheduling. Supply the same lowercase DNS suffix
for related hosts. The scheduler checks the suffix on label boundaries and
rejects overlapping groups. It does not infer ownership, aliases or public
suffixes. Use one seed per exact HTTPS origin. Default port 443 and an omitted
port share one origin. IP literals, credentials, queries, fragments and
non-ASCII DNS labels are excluded. The manifest accepts 1–64 sites and up to
256 KiB.

## Start a batch

Use a new private output directory. The example can run the first and third
sites together. The second waits until the first releases its domain slot.

```sh
python -B integrations/clients/crawl_pool.py sites.csv --live \
  --dashdom target/release/dashdom --output survey --workers 2 --per-domain 1
```

Each worker runs `dashdom --https-only --allow-origin=ORIGIN crawl URL`
with one in-flight request, native robots checks and zero retries. All
requests stay on that origin. Pages can link beyond the seed **path**.
Private-network access, scripts, sitemaps and free-form native arguments
are unavailable. Each site has independent native pacing. The domain limit
controls simultaneous crawls and does not combine their request clocks.
All workers run as your local account.

| Option | Default | Range and scope |
| --- | ---: | --- |
| `--workers` | 2 | 1–8 active sites |
| `--per-domain` | 1 | 1 through the worker count per declared group |
| `--max-pages` | 5 | 1–100 document attempts per site, including redirects and failures |
| `--page-budget` | 100 | 1–6400 across all sites. Reject the plan if site count times max pages exceeds this value |
| `--max-depth` | 2 | 0–10 link hops per site |
| `--delay-ms` | 2000 | 500–60000 between starts on one origin. Longer robots delays take precedence |
| `--timeout` | 120 | 1–3600 seconds per native process, including permission checks and pacing |

The document budget excludes each site's robots lookup and up to five
same-origin robots redirects. Native resumable exports skip query URLs.
Keep `survey/site-001/`, `survey/site-002/` and other numbered directories
private. Site numbers follow CSV order, even when workers finish out of
order. The command prints only site numbers, statuses and bounded counts.

## Recover interrupted work

`survey/batch.json` records a digest of the ordered jobs, options and
executable, with one status per site. The scheduler saves `interrupted`
before launching a worker and replaces that status with the outcome on
completion. A normal interruption stops scheduling and waits for active
workers to finish or time out. A timeout terminates and reaps that process.
Use the same input, settings and executable to start **only pending sites**.

```sh
python -B integrations/clients/crawl_pool.py sites.csv --live --resume \
  --dashdom target/release/dashdom --output survey --workers 2 --per-domain 1
```

The command exits successfully when every site is `done`. This means the
bounded native queues completed without page failures. Check `blocked` and
`skipped_queries` for excluded links. A denied seed is `denied`. Terminal
page errors produce `partial`. A truncated crawl or pending queue takes
precedence as `limited`. A native process or report failure is `failed`.
Timeouts and unconfirmed attempts remain `timeout` or `interrupted`.

The scheduler never automatically repeats a claimed site, even if it stopped
before its first request. To continue one site, inspect its last complete
native checkpoint and use the [native resume procedure](../../docs/CRAWLING.md#export-a-resumable-crawl)
with the same origin restriction, seed and crawl settings in a fresh output
directory. Uncommitted GETs can repeat. This is a separate operation and
leaves the batch record unchanged.

One writer may use a batch directory. After a force stop, verify that all
workers have exited before removing a stale `.active` marker. Keep the
original state files together on a trusted local filesystem. Atomic file
replacement protects against interrupted writes. The digest cannot
authenticate externally modified files.

## Test locally

```sh
python -B integrations/clients/test_crawl_pool.py
python -B integrations/clients/test_crawl_pool.py --dashdom target/release/dashdom
```

The first command uses synthetic workers. The second also exercises a
successful export, permission denial, native failure, timeout cleanup and
checkpoint continuation on temporary loopback origins. Only the test
fixture grants private-network access.
