# Memory with 500 active JavaScript tabs

All 500 tabs used IndexedDB, cancelled a WebSocket and formatted a UTC
date on every visit. The [new build](https://github.com/DattaDhebe/dashdom/commit/6da3b85be55c4aa947ea97531650ddb01a743e27)
completed both trials under the 1,024 MiB limit. The
[earlier build](https://github.com/DattaDhebe/dashdom/commit/ec47cb7a631cdf02421420d0515060c07eef345b)
exceeded the limit on both revisits. Both are development builds after
v2.1.1. Their [executable hashes](paired.json) distinguish them.

![Working set peaks on Windows x64. The earlier runs stopped at 2,500 calls. Both new runs finished 4,500 calls.](budget.svg)

## Where the earlier runs stopped

On 1 January 2027 we used Windows GNU x64 builds on a shared host with
an active stability trial. In each comparison, 20 MCP processes each opened 25 named tabs. The server
held every first response until it saw all 500 requests. Each page had
to observe the socket close, format the Unix epoch as `01/01/1970` and
finish an IndexedDB transaction before setting its readiness marker.
The first visit wrote a per-tab value. The revisit had to find that value.
After closing, a new session with the same ID had to find an empty store.
The test also checked button handlers, cookies, history and web storage.

| Order and record | Build | Open | Revisit | Reopen | Verified GETs | Calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [1](active-previous-first.json) | Earlier | 925.39 MiB | 1,054.25 MiB | Stopped | 1,000 | 2,500 |
| [2](active-new-first.json) | New | 874.07 MiB | 1,007.09 MiB | 896.24 MiB | 1,500 | 4,500 |
| [3](active-new-second.json) | New | 889.53 MiB | 1,008.74 MiB | 907.76 MiB | 1,500 | 4,500 |
| [4](active-previous-second.json) | Earlier | 927.42 MiB | 1,053.60 MiB | Stopped | 1,000 | 2,500 |

The two earlier runs completed every revisit check. The memory sample
then stopped each trial before the first close. Both new runs verified
all six phases and 1,500 readiness waits. Worker shutdown was clean in
all four runs. The 30-second deadline, memory budget, script, planned
request counts and concurrency settings stayed the same.

The smallest margin was **15.26 MiB**. The driver sums worker working
sets at startup and after each completed phase. Shared pages can count
more than once and brief spikes can go unobserved. These runs test
session state on one machine. They do not establish a sustained capacity
or measure 500 live socket connections.

## What changed

Pages now load the [request module](../../../src/script/requests.js)
only when needed. The date, socket and storage APIs work independently.
The 500-tab pages use all three and skip the request module. A page using
Fetch, XHR, response streams, Blobs, workers or EventSource still pays
for that module. The load test in a separate Windows debug run counted
141 functions, 13,894 code bytes and 57,668 additional QuickJS heap bytes
before the factory ran. Process memory also includes the objects the
factory creates, native allocations and allocator overhead.

The module loads synchronously inside the current callback.
`fetch` remains a normal function even before a page calls it. The
eight [constructor names](../../SPEC.md#engine-and-compatibility) use configurable
accessors. Repeated reads share an identity in that page. Inspecting the
descriptor's `value` directly can return `undefined`. Deleting or
replacing a name persists when another constructor loads. Network
restrictions, transaction checks, worker limits and cancellation rules
are unchanged.

## Comparison without the extra APIs

The original scripted trial checks the same six phases without the
additional readiness waits, database, socket or date operations.
Each run finished all 3,000 calls and 1,500 verified requests.

| Pair | Earlier peak | New peak | Difference |
| --- | ---: | ---: | ---: |
| Earlier first | [916.17 MiB](previous-first.json) | [852.32 MiB](new-first.json) | 63.85 MiB less |
| New first | [928.88 MiB](previous-second.json) | [846.62 MiB](new-second.json) | 82.26 MiB less |

See also the [previous study](../on-demand-apis/) and its earlier
[over-budget attempt](../slot-events/#500-simultaneous-scripted-tabs).

## Ten tabs in a fresh process

We ran 30 pairs of fresh processes per trial and alternated launch order.
Each process opened ten scripted pages together. The larger pages added
1,000 divs with a span inside each. Every build completed all 7,200 checks
and 3,600 requests. The memory readings below are private process memory
at the tenth open. The last two columns use medians of differences within
pairs and 95% bootstrap intervals. Positive values mean the new build
used less memory or took less time.

| Trial and raw data | Earlier median (MiB) | New median (MiB) | Paired savings (MiB) | Paired time saved (ms) |
| --- | ---: | ---: | ---: | ---: |
| [Standard](standard/report.json) · [raw](standard/opens.jsonl) | 17.70 | 16.37 | 1.30 [0.82, 1.78] | 0.61 [0.23, 1.93] |
| [Repeat](standard-repeat/report.json) · [raw](standard-repeat/opens.jsonl) | 17.49 | 16.29 | 1.46 [1.31, 1.67] | 0.55 [0.06, 0.71] |
| [Large](dense/report.json) · [raw](dense/opens.jsonl) | 33.46 | 32.67 | 0.93 [0.52, 1.52] | 1.18 [−0.41, 2.74] |
| [Repeat](dense-repeat/report.json) · [raw](dense-repeat/opens.jsonl) | 33.65 | 32.95 | 0.87 [0.30, 1.21] | 0.23 [−1.81, 2.85] |

All four memory intervals excluded zero. The standard pages opened
slightly faster in these trials. Both time intervals for large pages
included zero.

## General automation timing

The [paired benchmark](paired.json) ran 80 rounds of 20 tasks per build
and sampled process private memory 1,600 times per build in separate
passes. The [raw observations](paired.jsonl.gz) retain both schedules.

| Build | Median per 20 tasks | P95 | Highest private memory sample |
| --- | ---: | ---: | ---: |
| Earlier | 56.23 ms | 72.36 ms | 8.64 MiB |
| New | 56.13 ms | 66.59 ms | 8.33 MiB |

The 95% intervals for the paired ratio of new to earlier time were
0.943–1.040 and 0.920–1.013. Both included 1. The data do not establish
a general speedup. The 50 ms and 5 MiB targets remain open.

## Compatibility checks

Both DashDOM builds and the named reference browsers passed all 47
local checks. These fixtures include JavaScript-off controls. They add
no public-site compatibility credit.

| Checks | Earlier | New | Reference browsers |
| --- | ---: | ---: | --- |
| Data, encoding and streams | [24/24](data-before.json) | [24/24](data-after.json) | Chrome, Edge, Firefox |
| Browser APIs | [16/16](web-api-before.json) | [16/16](web-api-after.json) | Chrome, Edge, Firefox |
| Binary responses and previews | [3/3](blobs-before.json) | [3/3](blobs-after.json) | Chrome, Edge, Firefox, WebKit |
| Worker scripts and object URLs | [4/4](workers-before.json) | [4/4](workers-after.json) | Chrome, Edge, Firefox, WebKit |

The new build passed [987/987 URL cases](url.json) and the
[v1.0 client contract](legacy.json). The [Python and Node Playwright
clients](playwright.json) each passed 116/117 operations. The restriction
on `data-code` in `read.all` remains.

The Windows public-read suite yielded **no score**. Two attempts timed
out at the timetable. The [recorded run](mcp-interrupted.json) completed
the example and timetable reads, then timed out waiting for the IANA
page. A separate HTTPS request for the timetable also timed out. The
[previous 64/64 result](../on-demand-apis/mcp.json) belongs to the earlier
build. The [Linux x64 run](https://github.com/DattaDhebe/dashdom/actions/runs/53157491248/job/164615902261)
completed **64/64** reads with a separate package and network. That
[check](../../../benchmarks/compat/README.md) covers eight public URLs.

## Reproduce or replay

Follow the [scale instructions](../../../benchmarks/compat/SCALE.md)
for both workloads. The comparison uses `--sessions 500 --javascript
--max-rss-mib 1024` and adds `--active-apis` for the heavier test. Launch
the earlier build first, the new build twice and the earlier build last.
The offline verifier checks the two interrupted results separately.
The normal scale checker always rejects them.

```sh
python -B scripts/render_active.py --check
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
python -B benchmarks/compat/web_api.py --suite data --compare docs/results/active-tabs/data-before.json docs/results/active-tabs/data-after.json
python -B benchmarks/compat/web_api.py --compare docs/results/active-tabs/web-api-before.json docs/results/active-tabs/web-api-after.json
```

To repeat the local browser comparisons, use Python Playwright with
Firefox and WebKit, installed Edge and a Chrome executable. Run each
command for each DashDOM binary with new output paths.

```sh
python -B benchmarks/compat/web_api.py --dashdom BINARY --suite data --browser chrome --chrome CHROME --browser edge --browser firefox
python -B benchmarks/compat/web_api.py --dashdom BINARY --browser chrome --chrome CHROME --browser edge --browser firefox
python -B scripts/check_blob_reads.py BINARY --chrome CHROME --all-browsers --output blobs.json
python -B scripts/check_worker_blobs.py --dashdom BINARY --chrome CHROME --output workers.json
```

On Windows, install psutil and use [the paired timing and ten-tab
commands](../on-demand-apis/#reproduce) with the two builds identified above.
