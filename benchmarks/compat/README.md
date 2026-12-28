# Browser compatibility checks

The [corpus](sites.csv) lists 100 candidate public HTTPS pages on distinct
hosts. Each row specifies a language, CSS selector and expected text fragment.
These are test inputs. A site counts as checked only if the run collected its
document and the engine processed it. The list has no guarantee of availability
or permanent wording.

## Run the local checks first

Use Python 3.11+ from the repository root. The first command tests the runner
with mocked public requests. The second exercises a real DashDOM executable on
seven local pages. On Windows add `.exe` to the executable path.

```sh
python -B benchmarks/compat/test_compat.py -v
cargo build --locked
python -B benchmarks/compat/run.py --dashdom target/debug/dashdom
```

The cases check a heading, a link with hidden text, a Japanese title, an Arabic table cell, a French
link, a Spanish result populated by a timer and a module that clicks a button
and updates the DOM. Only the last two pages run JavaScript. They exercise
script execution and event dispatch. For a longer workflow with agent-driven
actions, use [the train exercise](../../scripts/compare_routes.py).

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

## URL constructor tests

[Download the pinned WPT JSON file](https://raw.githubusercontent.com/web-platform-tests/wpt/5967c3ce7f835c31e52b70f2e44d758095873353/url/resources/urltestdata.json)
as `target/urltestdata.json`. The driver checks its SHA-256 before
reading the vectors. It runs the same constructor and field comparisons in
each engine. The URLs under test are parsed in memory and never requested.

```sh
python -B benchmarks/compat/wpt_urls.py target/urltestdata.json --dashdom target/release/dashdom \
  --browser chrome --browser edge --browser firefox --baseline docs/results/compat-windows/urls.json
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
