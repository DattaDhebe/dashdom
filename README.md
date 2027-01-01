![DashDOM. An orange paper swift flies over a mountain range at sunrise.](assets/dashdom.svg)

## A fast, lightweight browser engine for automation, crawling and AI agents. JavaScript execution, no graphical rendering.

DashDOM runs page scripts with QuickJS and gives you the live DOM. Automate
a form, extract links for a crawler, or let an AI agent read a page after
it updates. Use the JSON CLI, embed the Rust library or connect over local
MCP. One executable runs without a separate browser, model account or API key.

[Download DashDOM](https://dattadhebe.github.io/dashdom/install.html) · [Install](#install) · [Extract links](#extract-links-for-a-crawler) · [Connect your agent](#connect-your-agent) · [Follow a session](#follow-a-session) · [▶ Watch the benchmarks](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.1) · [Website compatibility](#website-compatibility) · [Rust API](docs/RUST.md)

[**Developer challenges →**](https://dattadhebe.github.io/dashdom/challenges.html) · [Español](https://dattadhebe.github.io/dashdom/challenges.html?lang=es) · [Selector tutorial](https://dattadhebe.github.io/dashdom/) · [♡ Sponsor DashDOM](https://github.com/sponsors/DattaDhebe) · [Brave Rewards](https://github.com/DattaDhebe#brave-rewards)

### Try a JavaScript page

After [installing DashDOM](#install), find the first train with bike
space and step-free access. The page computes the match in JavaScript.

```sh
dashdom navigate "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free" --markdown
# G24 · 08:15 → 08:45 · Platform 3
```

Run the same command with `--no-js` to see the timetable before the
page selects a train. The result above appears only with scripts enabled.

## Benchmarks

[Explore benchmark history](https://dattadhebe.github.io/dashdom/history.html) ·
[Review compatibility results](docs/compat-summary.md) ·
[Inspect a local session](integrations/devtools/)

On Windows 11, [DashDOM v2.1.1](docs/results/v2.1.1/) from the published ZIP took
**68.9 ms** for 20 local tasks at the median. Chrome for Testing took
**8.4×** as long, Edge **10.9×** and Playwright Firefox **12.3×**.
Each browser returned the expected answers on all 1,600 measured tasks.

[![DashDOM speedup on this workload. Chrome 8.4×, Edge 10.9×, Brave 10.2×, Playwright Firefox 12.3× and Playwright WebKit 6.6×.](docs/results/release-windows/v2.1.1/browser-times.svg)](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.1)

[**▶ Play the six-browser comparison**](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.1) ·
[Compare Windows releases](docs/results/release-windows/) ·
[Raw samples](docs/results/release-windows/v2.1.1/timing/raw.jsonl.gz)

The test used DashDOM over MCP and Playwright for the other browsers.
The 80 rounds exclude startup. In a separate run, the highest sampled
private memory was **7.6 MiB** for DashDOM and
**763.2 MiB** for Chrome, including child processes. Brief peaks
may be higher. Background work and system load varied between release runs.
The [development build](docs/results/engine-4275478/) has separate measurements.

DashDOM's 95th percentile was **82.4 ms** over all 80 rounds.
Its median was **69.8 ms** in the first 40 rounds and **67.6 ms**
in the last 40 rounds.
[Compare the two schedules](docs/results/v2.1.1/#variation-between-the-two-schedules).

### Memory use with 500 JavaScript tabs

[Development build 5240077](docs/results/mixed-tabs/) loads 21 groups
of JavaScript APIs on first use. In two runs with 500 active tabs,
peak memory fell by **90 to 121 MiB** compared with 6da3b85. Each tab
used IndexedDB, cancelled a WebSocket and formatted a UTC date.

The heavier test also used Blob URLs, fetch, streams, ranges and
structured cloning. Both 450-tab runs finished. At 500 tabs one run
finished at **997.93 MiB** and the other stopped at **1,038.06 MiB**,
above the 1,024 MiB limit.

[![Windows x64 memory across three 500-tab workloads. The new build finished five of six trials.](docs/results/mixed-tabs/peaks.svg)](docs/results/mixed-tabs/)

The measurements sum worker working sets at phase boundaries. Shared
pages can count more than once, and short spikes can go undetected.

#### Earlier trials

[Development build 6da3b85](docs/results/active-tabs/) completed **4,500
MCP calls** in each of two 500-tab trials. Every tab used IndexedDB,
cancelled a WebSocket and formatted a UTC date. The earlier build exceeded
the 1,024 MiB limit at revisit both times. Loading request and stream
APIs on first use left **15.26 to 16.91 MiB** below the limit on these
pages, which skipped those APIs.

[![500 active tabs on Windows. Peak samples fell from 1,054 and 1,054 MiB to 1,007 and 1,009 MiB.](docs/results/active-tabs/budget.svg)](docs/results/active-tabs/)

[Development build ec47cb7](docs/results/on-demand-apis/) loads IndexedDB,
WebSocket and date formatting when a page first uses them. On pages that
skipped these APIs, the highest sampled working set fell by **35.1 MiB**
in one pair of runs and **54.8 MiB** in the other. We reversed the launch
order for the second pair. Each run checked all 500 tabs through a click,
a revisit and a fresh session.

[![Seven memory samples from each of four Windows trials. The later build peaked at 912 and 924 MiB.](docs/results/on-demand-apis/tabs.svg)](docs/results/on-demand-apis/)

All four runs stayed under 1,024 MiB. An [earlier attempt](docs/results/slot-events/#500-simultaneous-scripted-tabs)
on the previous build exceeded that limit at open. The startup spike
remains unexplained. See the [previous 500-tab checks](docs/results/page-startup/#500-simultaneous-tabs)
and [100-tab session trial](docs/results/page-startup/scripted-100.json).

The [first 24-hour attempt](docs/results/engine-5c0e7ed/#endurance)
stopped after 6 h 52 min when two revisits failed. A later [v2.1.1 trial](docs/results/v2.1.1/week-interrupted.md)
recorded 38,900 successful session lifecycles before a host restart.
Neither trial establishes continuous operation for a day or a week.

### Opening ten JavaScript sessions together

[Build 5240077](docs/results/mixed-tabs/#ten-tabs-in-a-fresh-process)
saved **1.81 to 2.39 MiB** in median paired private memory at the
tenth open compared with 6da3b85. Opening times varied. The first
large-page trial took 2.16 ms longer and the repeat was inconclusive.

[Build 6da3b85](docs/results/active-tabs/#ten-tabs-in-a-fresh-process)
saved **0.87 to 1.46 MiB** of private memory at the tenth open compared
with ec47cb7, measured as median paired differences across four trials.
The separate 20-task comparison showed no clear speed change.

Across [120 pairs of fresh processes](docs/results/on-demand-apis/#private-memory-with-ten-tabs),
ec47cb7 saved **0.66 to 1.36 MiB** in median paired private memory at
the tenth reply, depending on the trial. Opening times were inconclusive.

[Development build 607fbc0](docs/results/runtime-pools/) used less private
memory than 0cdcfcc when ten tabs opened together. Median paired savings
were **0.28 and 0.42 MiB** on standard pages and **1.00 and 0.79 MiB**
on pages with 1,000 extra pairs of HTML elements. Each row below covers
30 pairs of fresh Windows processes. All four timing intervals cross zero.

[![Ten concurrent tabs on Windows. Private memory fell across four trials. Open times were inconclusive.](docs/results/runtime-pools/opens.svg)](docs/results/runtime-pools/)

#### Earlier packaged releases

The median time to the tenth verified reply was **16.8 ms** in
v2.0.2 and **16.6 ms** in v2.1.0. Timing starts when the server
releases all ten local responses. Across 30 pairs of fresh processes the
median v2.0.2 to v2.1.0 time ratio was **1.010×** with a 95% bootstrap
interval of **0.923× to 1.128×**. The interval includes 1, so the result is inconclusive.

[![Ten simultaneous JavaScript sessions on Windows. Each step shows the median time to the next verified reply.](docs/results/v2.1.0/startup/tabs.svg)](docs/results/v2.1.0/#ten-concurrent-javascript-opens)

Including process launch and MCP initialization, the medians were
**38.7 ms** in v2.0.2 and **36.3 ms** in v2.1.0.
[See the paired results](docs/results/v2.1.0/#ten-concurrent-javascript-opens)
or [repeat the test](benchmarks/compat/STARTUP.md).

In the [matched warm sessions](docs/results/v2.1.0/#matched-warm-sessions),
the highest sampled private memory was 8.91 MiB in v2.0.2 and 8.11 MiB in v2.1.0.
The corresponding medians were 66.5 and 68.2 ms per round. Neither schedule
showed a clear timing advantage for either version.
The [previous comparison](docs/results/v2.0.2/#ten-concurrent-javascript-opens) covers v2.0.1 and v2.0.2.

### Startup on six platforms

[![DashDOM v2.1.1 on six shared GitHub runners. Median startup ranged from 3.82 ms to 13.28 ms over five launches per runner.](docs/results/v2.1.1/hosted.svg)](docs/results/v2.1.1/#hosted-process-measurements)

The [30 startup samples](docs/results/v2.1.1/hosted.json) include MCP
initialization and tool discovery. Idle memory measures a process with
no page loaded. Windows ARM64 was tested in CI only.

<details>
<summary>Explore the original v1.0.0 desktop study</summary>

[Replay v1.0.0](https://dattadhebe.github.io/dashdom/browsers.html?build=v1.0.0) ·
[How we measured speedup](#measured-performance) · [MCP reply sizes](#compact-mcp-replies)

<p align="center">
  <a href="https://dattadhebe.github.io/dashdom/browsers.html?build=v1.0.0"><img src="./assets/chrome-time.svg" width="390" alt="Median round time. DashDOM 81.1 ms and Chrome for Testing 903.6 ms. DashDOM speedup of 11.1×."></a>
  <a href="docs/BENCHMARKS.md#private-memory-on-windows"><img src="./assets/chrome-memory.svg" width="390" alt="Highest sampled private memory. DashDOM 7.2 MiB and Chrome for Testing 715.0 MiB. DashDOM used 99.0% less."></a>
</p>

In a [separate Windows run](docs/BENCHMARKS.md#private-memory-on-windows),
the highest sampled private memory was **7.2 MiB** for DashDOM and
**715.0 MiB** for Chrome for Testing. Samples include child processes
after each task. Brief peaks between samples could be higher.

</details>

## Browser architecture

[![How DashDOM routes CLI, MCP and Playwright requests to the Rust browser engine](assets/architecture.svg)](docs/ARCHITECTURE.md)

The animation traces each request from the client to the Rust engine and
back. The [architecture guide](docs/ARCHITECTURE.md) walks through a field
edit, explains how revisions prevent stale actions and shows where OS
restrictions apply.

## New in v2.1.1

[Download v2.1.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1) ·
[Verification report](docs/results/v2.1.1/) ·
[Upgrade from v2.1.0](docs/MIGRATION.md#upgrade-to-211) ·
[JavaScript and Markdown checks](#javascript-and-markdown-over-mcp)

Blocking classic scripts can insert complete HTML fragments with
`document.write()` and `document.writeln()`. Markdown previews show more
records and reserve space for live form results, alerts and status messages.

## Earlier v2.1.0 checks

[Download v2.1.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.0) ·
[Verification report](docs/results/v2.1.0/) · [Changes and limitations](CHANGELOG.md)

If a page has more than 64 scripts, [adjust the per-page limit](docs/CRAWLING.md#script-count-per-page)
without increasing its network or memory allowance.

```sh
dashdom crawl https://example.org/ --javascript --max-scripts 96 --extract h1 --compare-static
```

Choose 1–256 scripts. The default remains 64. Add
[`--recover-scripts`](docs/CRAWLING.md#partial-reads) to let independent
scripts continue after an ordinary module error, even after top-level
`await`. Check `pages[].script_issues` before relying on the text.
The [upgrade guide](docs/MIGRATION.md#upgrade-to-210) explains when to
start a new crawl checkpoint.

The [five local test pages](docs/results/v2.1.0/#script-limits-and-module-recovery)
include a page with 97 scripts. With a limit of 96 and recovery enabled,
DashDOM read the other four pages and stopped on that one. The default
settings read one page. The [three public reads](docs/results/v2.1.0/#three-public-pages)
are a separate check and do not change the 100-site score.

## Earlier v2.0.2 checks

[Download v2.0.2](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.2) ·
[Release checks](docs/results/v2.0.2/) · [Changes and limitations](CHANGELOG.md)

When several tabs start together, the worker compiles the built-in browser
APIs once. Each tab keeps a separate JavaScript runtime. The crawler now
waits for the configured selector and network conditions before taking
its first snapshot. [Upgrade an existing deployment](docs/MIGRATION.md#upgrade-to-202).

## Earlier v2.0.1 checks

[Download v2.0.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.1) ·
[Release checks](docs/results/v2.0.1/) · [Changes and limitations](CHANGELOG.md)

With [script recovery](docs/CRAWLING.md#partial-reads) enabled, an
independent module can still load the article when another module has a
missing dependency. Later startup listeners can still update the page
after a handler fails. [Compare five local pages](docs/results/recovery/)
with the previous ZIP and five reference browsers.

## Earlier v2.0.0 checks

[Download v2.0.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.0.0) ·
[Release checks](docs/results/v2.0.0/) · [Changes and limitations](CHANGELOG.md)

[Embed a reader in Rust](docs/RUST.md) or read pages from
[Go](integrations/go/) and [Java](integrations/java/). Existing
CLI and MCP clients keep the [same contract](docs/STABILITY.md).

The optional [worker coordinator](integrations/cluster/) lets a host
divide an approved reading list among workers. Each job starts with
an empty session and scripts disabled. An optional [SQLite journal](integrations/cluster/#recover-a-stopped-queue)
lets a stopped host resume unclaimed jobs without repeating uncertain reads.
A separate
[approval helper](integrations/workflows/APPROVALS.md) lets a person
review a button action on an interactive tab.

[Upgrade from 1.x](docs/MIGRATION.md#upgrade-to-200) ·
[Review the 500-tab test](docs/results/static-sessions/) ·
[Check the Linux worker](docs/results/worker-85e66ea/)

<details>
<summary>Earlier releases and measurements from v1.1 to v1.9</summary>

## Earlier v1.9.0 checks

[Download v1.9.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.9.0) ·
[Release checks](docs/results/v1.9.0/) · [Changes and limitations](CHANGELOG.md)

A pending page update can change the revision between a button lookup
and a click. DashDOM now resolves an immediate named button click on
the page worker. Explicit revision checks still apply. The Python and
Node clients also bound the time they spend shutting down.

[Plan an upgrade](docs/MIGRATION.md) ·
[Check build provenance](docs/DEVELOPMENT.md#source-inventory-and-signed-provenance) ·
[Run an endurance trial](benchmarks/compat/SEVEN_DAY.md)

## Earlier v1.8.0 checks

[Download v1.8.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.8.0) ·
[Release checks](docs/results/v1.8.0/) · [Changes and limitations](CHANGELOG.md)

Follow a browser session from page load to the last action. The optional
[inspector](integrations/devtools/) shows a request waterfall, console
summaries and changes between DOM samples. Export the trace as JSON,
view it locally or save it in OpenTelemetry format.

[Record a demo](integrations/devtools/) ·
[Explore benchmark history](https://dattadhebe.github.io/dashdom/history.html) ·
[Review test coverage](docs/compat-summary.md)

## Earlier v1.7.0 checks

[Download v1.7.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.7.0) ·
[Release checks](docs/results/v1.7.0/) · [Changes and limitations](CHANGELOG.md)

Run `dashdom setup --agent all` to preview settings for Claude Code,
Codex, Cursor, Gemini CLI and GitHub Copilot in VS Code. By default an
agent gets a fresh, JavaScript-free reader for each page. Choose
`--access browser` for tabs, JavaScript and form actions. The host
retains its approval settings.

[Set up one project](#connect-your-agent) ·
[Use Python or TypeScript](integrations/clients/) ·
[Connect a framework](integrations/frameworks/)

## Earlier v1.6.0 checks

[Download v1.6.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.6.0) ·
[Release checks](docs/results/v1.6.0/) · [Changes and limitations](CHANGELOG.md)

Pages can now react to DOM edits, keep records in an in-memory IndexedDB
database and communicate with a dedicated worker. The engine delivers
server-sent events as they arrive and exchanges WebSocket text messages.
Each page can use one same-origin connection of each kind at a time.

[Explore the web API results](#web-api-comparisons) ·
[Check the supported APIs](docs/SPEC.md) · [Read the changelog](CHANGELOG.md)

## Earlier v1.5.0 checks

[Download v1.5.0](https://github.com/DattaDhebe/dashdom/releases/tag/v1.5.0) ·
[Release checks](docs/results/v1.5.0/) · [Changes and limitations](CHANGELOG.md)

Choose a concurrency limit for independent reads or crawl several sites
with separate exports and budgets. Both schedulers are optional Python
helpers in the [source tree](integrations/clients/). The native executable
still works on its own.

| Task | Where to start |
| --- | --- |
| Read a batch of static or scripted pages | [Run a bounded worker pool](integrations/clients/READ_POOL.md) |
| Keep one busy domain from occupying every worker | [Schedule site crawls](integrations/clients/CRAWL_POOL.md) |
| Check whether the same static document changed | [Revalidate a strong ETag](docs/SPEC.md#conditional-static-navigation-source-build) |
| Limit how long a session reuses pinned addresses | [Set a DNS recheck interval](docs/SPEC.md#dns-rechecks-source-build) |

Version 1.5 also reuses selectors and parses large documents in chunks.
In [two CLI trials](docs/results/cli-5c0e7ed/), median peak working memory
fell 18.6% on the large fixture and rose 0.5% on the small one.

## Earlier v1.4.0 checks

The [release checks](docs/results/v1.4.0/) cover all 29 assets and
the v1.3.0 upgrade. Median startup through tool discovery ranged from
**3.39 to 20.20 ms** on six shared GitHub runners.
Intel macOS missed the 20 ms startup target by 0.20 ms.

Use the [crawler](docs/CRAWLING.md) to follow sitemap entries,
pagination and canonical links on one origin. Compare two runs and
keep changed records in JSONL, CSV or Markdown. The crawler can read
JSON-LD, articles and tables and check the result against a local schema.
Use [`--path-prefix /docs`](docs/CRAWLING.md#limit-requests-to-one-path)
to limit a documentation crawl to one part of the site.

When a page has a missing module or a broken startup listener,
[`--javascript --recover-scripts`](docs/CRAWLING.md#partial-reads) lets
independent scripts continue. Check `pages[].script_issues` before using
the result. A late script failure can leave the text incomplete.

For a page that fills in a result after a timer, use `--wait-for` with
the result's selector. The [scripted crawler](docs/ARCHITECTURE.md#javascript-startup)
waits before taking its first snapshot. A quiet network can precede a
scheduled update.

```sh
dashdom crawl https://example.org/ --sitemaps --pagination --adaptive --structured --fingerprints --output first
dashdom crawl https://example.org/ --sitemaps --pagination --adaptive --structured --incremental first/fingerprints.json --changed-only --output second
```

[![A crawl resumes by rechecking robots.txt and requesting only the unfinished page](assets/crawl-recovery.svg)](docs/ARCHITECTURE.md#how-the-crawler-resumes)

The [six recovery checks](docs/results/engine-1638528/#recovering-a-crawl)
matched the uninterrupted exports byte for byte after the test stopped a
running process. Uncommitted requests may repeat. The [crawl guide](docs/CRAWLING.md)
explains what the checkpoint stores, when query links are skipped and
how changes are detected.

The v1.4 development bridge also passed **116 of 117** Playwright
operations in both Python and Node.js. The [load check](docs/results/playwright/)
now distinguishes frame commit from the later load event. One check
requires a protected attribute. [Browse the matrix](https://dattadhebe.github.io/dashdom/playwright.html).

## Earlier v1.3.0 checks

The [release checks](docs/results/v1.3.0/) cover all 29 assets and
the v1.2.1 upgrade. Median startup through tool discovery ranged from
**3.58 to 14.78 ms** on six shared GitHub runners.

Use the [source broker](integrations/isolation/) to restrict an agent to
selected tools and origins. Give a named tab its own site or discard the
worker after each workflow. The [native checks](docs/results/engine-20b7a85/)
cover both architectures on Linux, macOS and Windows. The limits differ
by platform. An independent review is pending.

## Earlier v1.2.1 checks

The [release checks](docs/results/v1.2.1/) cover all 29 assets and
the v1.1.0 upgrade. Median startup through tool discovery ranged from
**3.46 to 14.97 ms** on six shared GitHub runners.

The [Playwright bridge](https://github.com/DattaDhebe/dashdom/releases/tag/v1.2.1) passed **115 of 117** non-rendering
operations in both Python and Node.js. The [archived results](docs/results/playwright/dashdom-cf23c3d.json)
show the outcomes for each client. The two earlier gaps
involve a protected attribute and the timing of the load event. Use the
matching source worker and bridge to try [same-origin frames](integrations/cdp/matrix/FRAMES.md)
and click-triggered popups. Each popup runs in a fresh worker.

## Earlier v1.1.0 checks

The [v1.1.0 release](https://github.com/DattaDhebe/dashdom/releases/tag/v1.1.0)
includes five native builds for Linux, macOS and Windows. The
[release checks](docs/results/v1.1.0/) cover the binaries, agent packages
and startup measurements.

The [development benchmark](docs/results/engine-5fd2016/#windows-timing-and-memory)
measured 142.9 ms per 20-task round and 8.4 MiB sampled private memory.
Both exceeded our targets. [Replay this run](https://dattadhebe.github.io/dashdom/browsers.html?build=5fd2016)
to compare all six engines on the same host.

The [implementation plan through v2.0.0](docs/VERSIONS.md) starts with
public reads, framework updates and reliable form actions. DashDOM supports
[late controls and exact-text waits](docs/SPEC.md),
[scripted crawling](docs/CRAWLING.md) and [four framework checks](tests/spa/).
See the [changelog](CHANGELOG.md) for scope and remaining limitations.

</details>

## Stable CLI and MCP

The [1.x and 2.x compatibility policy](docs/STABILITY.md) covers the JSON CLI
and the inputs to all 22 MCP tools. The
[v2.1.1 source archive](https://github.com/DattaDhebe/dashdom/archive/refs/tags/v2.1.1.zip)
includes the matching Python bridge and optional workers.

- **Agents** can keep using existing calls. CI compares each tool's
  arguments with the frozen 1.x contract and checks CLI and MCP replies.
  Use [`dashdom_workflow`](docs/SPEC.md#one-call-workflows) to load,
  interact, wait and extract in a single call.
- **Playwright** can [find controls](integrations/cdp/SELECTORS.md) past
  1,000 nodes by label, placeholder, title, alt text or test ID. Combined
  locators preserve document order.
- **JavaScript** can update a list with `replaceChildren()`, `append()` and
  `prepend()`. The [script checks](benchmarks/compat/) run each local
  example with JavaScript off and on.
- **Isolated workers** support [per-site tabs](integrations/isolation/ORIGINS.md),
  [disposable workflows](integrations/isolation/DISPOSABLE.md) and
  [tool permissions](integrations/isolation/PERMISSIONS.md) in the source
  broker. Check [OS restrictions](integrations/isolation/REPORT.md) on
  your host. The ordinary executable uses the host account's permissions.

## Browser capabilities

| Task | Verified behavior |
| --- | --- |
| [Drive a page with Playwright](integrations/cdp/PLAYWRIGHT.md) | Locate by CSS, role, label, text, test ID or [supported XPath and regex patterns](integrations/cdp/SELECTORS.md). Focus, type, select text, edit, check and click. The bridge has no layout or hit testing. |
| [Navigate and verify a workflow](integrations/cdp/PLAYWRIGHT.md) | Call `go_back()`, `go_forward()` and `reload()`. Check a page or a scoped locator with `to_match_aria_snapshot()`. MCP clients can list and revisit stable entries with `dashdom_history`. |
| [Inspect a page for an agent](integrations/cdp/PLAYWRIGHT.md#native-playwright-locators) | Read a structured accessibility snapshot with `aria_snapshot_json(mode="ai")`. Use its references to target a node. Read a fresh snapshot after a change. |
| [Separate agent sessions](integrations/isolation/) | Give each MCP tab or Playwright page its own worker. The MCP broker supports Linux x64 and ARM64 confinement, Windows Job Objects, macOS CPU and file limits or restricted Docker containers. |
| [Parse URLs](docs/results/v1.0.0/urls.json) | **987/987** pinned JavaScript URL constructor cases passed, up from 933. No cases were skipped. Network access stays limited to HTTP(S). |
| [Run JavaScript workflows](docs/results/v1.0.0/) | Scripts can build live select controls with `new Option()` and `select.add()`. All four [setup-page tasks](docs/results/v1.0.0/project.json) passed in DashDOM, Chrome, Edge and Firefox. |

## Website compatibility

### JavaScript and Markdown over MCP

The [published v2.1.1 Windows ZIP](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1)
passed **64/64 reads** on the original schedule. It read the authors
inserted by `document.write()` and included the selected train and platform
in Markdown. These fixes recovered all 12 misses from v2.1.0.

| Build | Markdown phrases | First CSS match | Total |
| --- | ---: | ---: | ---: |
| **DashDOM v2.1.1** | **32/32** | **32/32** | **64/64** |
| Lightpanda Cloud 1.0.11, earlier run | 32/32 | 32/32 | 64/64 |
| DashDOM v2.1.0, earlier run | 24/32 | 28/32 | 52/64 |

On 31 December 2026 we checked eight URLs four times in each mode.
Five URLs came from DashDOM’s own documentation. The v2.1.1 test kept
the original answers, including the desktop bundle link shown before
the download page changed. After the update, the same binary passed
[all 64 checks again](docs/results/mcp-reads/v2.1.1-updated.json) with the
new bundle version as the only change to the expected answers.
Only DashDOM ran again. On 1 January 2027, the
[v2.1.1 Windows download](docs/results/mcp-reads/v2.1.1-2027-01-01.json)
and [development build `0a3d0ef`](docs/results/selection-reads/on-demand/mcp.json)
each passed **64/64** on that schedule with the updated link.

[Compare scores by URL](https://dattadhebe.github.io/dashdom/results/mcp-reads/#by-url) ·
[v2.1.1 outcomes](docs/results/mcp-reads/v2.1.1.json) ·
[Expected answers](docs/results/mcp-reads/cases.json) ·
[Earlier runs](docs/results/mcp-reads/observations.csv) ·
[Repeat the checks](benchmarks/compat/#public-mcp-read-checks)

### Keeping the right text selected

When a page changes a train’s departure, DashDOM can read **G24 08:25
Platform 3** from the updated selection. If copying a setup command
fails, the page can leave both lines selected for manual copying.

Development build `ac3d891` passed **4/4** local workflows, up from
**1/4**. Across 35 edits, all **560** range positions matched Chrome,
Edge, Firefox and WebKit. These checks add no public-site credit.

Build `0a3d0ef` kept those results and loads the range API on first
use. Memory at initial open fell in both 500-tab comparisons. Peak
memory varied across runs.

[Compare the five browsers](docs/results/selection-reads/) ·
[Check memory at 500 tabs](docs/results/selection-reads/on-demand/) ·
[Use ranges and selections](docs/SPEC.md#dom-ranges-and-selections)

### Reading a transcript when playback is unavailable

Development build `a43c3b1` reads **G24 now leaves from platform 7**
even when the page shows that text only after a playback request fails.
DashDOM went from **1/3 to 3/3** on the same local pages. Chrome, Edge,
Firefox and WebKit also returned all three answers.

[Compare the fallback paths](docs/results/media-fallback/) ·
[How DashDOM keeps playback disabled](docs/SPEC.md#media-fallback-text)

### Reading an inline frame

Some pages build a preview inside a hidden frame before copying the
result to the main page. Development build `5a448ef` can read the ticket
**E12 Platform 7** even after the page changes its draft to “Expired”.
DashDOM went from **1/5 to 5/5** on the local frame tasks. Chrome, Edge,
Firefox and WebKit passed all five on both runs.

[Compare the answers](docs/results/frame-reads/) ·
[Try the frame API](docs/SPEC.md#inline-iframe-documents)

### Reading a departure in local time

A train leaves at 07:25 UTC on 1 July. A click on **Show London time**
should display **08:25**. Development build `b46792e` reads that answer
and handles the New York daylight saving change from 01:59 to 03:00.
DashDOM went from **1/5 to 5/5** on the same local pages. Chrome, Edge,
Firefox and WebKit also passed all five.

[Compare the five tasks](docs/results/date-reads/) ·
[Check 28 locales](docs/results/date-reads/#formatting-across-28-locales) ·
[Date and time limits](docs/SPEC.md#localized-dates-and-times)

### Reading a timetable from binary data

Development build `077ed44` reads **京都 Express / 16:25 / 7** from
both a text feed and a 20-byte binary feed. It also previews a ticket
created in memory. The previous build passed only the text check.
Chrome, Edge, Firefox and WebKit passed all three local checks.

[![A binary timetable has a marker, flags, time, platform, UTF-8 title and checksum. DashDOM preserves all 20 bytes.](assets/timetable-bytes.svg)](docs/results/blob-reads/)

[See the browser results](docs/results/blob-reads/#browser-comparison) ·
[Repeat the tests](docs/results/blob-reads/#reproduce) ·
[Blob and object URL limits](docs/SPEC.md#blobs-and-object-urls)

### Updating a server-rendered web component

DashDOM now recognizes shadow trees in the initial HTML. In a local
Lit example, an agent clicks **Add seat** and reads the updated total
from the page. The component keeps its original summary element.
DashDOM went from **2/12 to 12/12** on the separate browser checks.
Chrome, Edge and Firefox passed all 12 in both runs.

[![Declarative Shadow DOM tests. Ten new passes and two retained passes.](docs/results/declarative-shadow/cases.svg)](docs/results/declarative-shadow/)

The next development build also tells components when the content
assigned to a slot changes. It passed **[16/16 notification
checks](docs/results/slot-events/)**, up from 0/16. Chrome, Edge and
Firefox passed all 16. These checks run on local pages.

[Compare the builds](docs/results/declarative-shadow/) ·
[Try the Lit workflow](docs/results/declarative-shadow/#reproduce) ·
[Check supported features](docs/SPEC.md#declarative-shadow-dom)

### Loading data with Angular and updating a Lit template

In development build `a054d0f`, DashDOM now reads **Platform 4 at 11:34**
after two clicks in an Angular app. It also updates the seat count in a
Lit template without replacing the button. With JavaScript off, the
Lit page only says **Wait**.

[![Five local workflows. DashDOM improved from one pass to five. Chrome 159 passed all five.](assets/framework-clients.svg)](docs/results/framework-clients/)

[Edge, Firefox and WebKit](docs/results/framework-clients/#browser-comparison)
also passed all five local workflows.

[See the before and after results](docs/results/framework-clients/) ·
[Repeat the tests](docs/results/framework-clients/#reproduce)

### Reading a GOV.UK service menu

The development build now reads the CSS breakpoint that GOV.UK Frontend
uses to open its desktop menu. DashDOM went from **2/4 to 4/4** on the
[local menu and accordion checks](docs/results/service-navigation/).
Chrome, Edge, Firefox and WebKit passed all four. The same DashDOM
build passed [64/64 public MCP reads](docs/results/service-navigation/mcp.json)
on eight URLs. The [style reader](docs/SPEC.md#root-custom-properties)
uses embedded rules and makes no external CSS requests.

### Reading content after a Vue transition

The development build supports repeating timers and animation frame
callbacks without drawing the page. In a [Vue 3.5.13 test](docs/results/scheduled-callbacks/),
the previous build timed out. DashDOM and Chrome now both read
**G24 on platform 3** after Vue finished the transition. The answer
was absent with JavaScript off.

### Parsing HTML with jQuery

The development build on `main` can parse HTML in a separate document,
move nodes into the live page and compare their order. In a
[local test with jQuery 3.7.1 and 4.0.0](docs/results/jquery/), DashDOM
and Chrome both put three stops in the expected order and read the
route after clicking a button. The previous build failed before the
click in both versions. [See the supported HTML APIs](docs/SPEC.md#parsing-html-into-a-separate-document).

When one jQuery ready handler threw an error, the crawler could still
read “Route 24” from the other handler with [script recovery](docs/CRAWLING.md#partial-reads)
enabled. Both [recovered answers](docs/results/jquery/#independent-ready-handlers)
were partial. The default strict mode stopped on the error.

### Public reads with JavaScript

[Development build 0cdcfcc](docs/results/web-reads/#development-build-0cdcfcc)
found **17 clean matches, 48 partial matches and 35 misses or unavailable
pages** across 100 sites. All 65 matched phrases were present in the
original HTML. The broader website compatibility target remains unverified.

In a [separate live rehearsal](docs/results/scripted-preflight/), DashDOM,
Chrome, Edge and Firefox all read the fourth author from a page that
creates its quotes with JavaScript. No engine found the answer in the
static control. This practice task adds no points to the 100-site score.

[![Each mark represents a site. Of 100 reads, 17 matched cleanly, 48 matched after a script issue and 35 missed or were unavailable.](assets/public-reads-0cdcfcc.svg)](https://dattadhebe.github.io/dashdom/compatibility.html?run=0cdcfcc)

[Explore all 100 sites](https://dattadhebe.github.io/dashdom/compatibility.html?run=0cdcfcc) ·
[Compare with 5a448ef](docs/results/web-reads/#development-build-0cdcfcc) ·
[Download the results](docs/results/web-reads/0cdcfcc.json)

Choose **Only changes since 5a448ef** to see three changes behind the
unchanged totals. Le Monde became a partial match, El País returned
HTTP 403 and GNU's failure category changed. Each study uses fresh
responses. The [message channel](docs/results/message-channels/),
[inline frame](docs/results/frame-reads/),
[binary timetable](docs/results/blob-reads/),
[Angular and Lit](docs/results/framework-clients/),
[Vue](docs/results/scheduled-callbacks/),
[Rust Book](docs/results/document-256471c/) and [jQuery](docs/results/jquery/)
tests use fixed files to isolate changes in how DashDOM runs JavaScript.

The [300-task study](benchmarks/compat/ROSTER.md) adds two questions.
Can JavaScript produce an answer missing from the original HTML? Can
one approved button change that answer without another request?
The [collector](benchmarks/compat/COLLECT_ROSTER.md) checks both against
Chrome, Edge and Firefox. Its local fixtures earn no public-site credit.

### Static HTML from 100 public sites

On 29 December 2026, DashDOM v1.0.0, Chrome, Edge and Firefox each passed
**63 of 100** original checks and **73 of 100** using previously reviewed
expectations. All four processed the same HTML with scripts disabled.
The 26 unavailable sites stay in the total.

[![Static extraction on 100 sites. v0.9.0 passed 65 original and 75 reviewed checks with 24 unavailable. v1.0.0 passed 63 and 73 with 26 unavailable. Both runs had 11 original misses and one reviewed miss.](assets/public-pages.svg)](docs/results/v1.0.0/#public-static-extraction)

Two sites that passed in the [earlier run](docs/results/v0.9.0/#public-static-extraction)
could not be collected this time. Results were unchanged on all 74 sites
available in both runs. **The 90% website compatibility target remains
unverified.** It requires representative tasks on sites that run JavaScript.

[Read the audit](docs/results/v1.0.0/#public-static-extraction) · [Inspect the results](docs/results/v1.0.0/first.json) · [Reproduce the check](benchmarks/compat/)

### Web API comparisons

DashDOM, Chrome, Edge and Firefox agreed on **73 of 74** selected
[local API cases](docs/results/web-api/) across successive v1.6
development builds. Chrome and Edge delivered custom element callbacks
in a different order during HTML replacement. All four passed the
eight SPA history cases, eight in-memory IndexedDB cases and
[ten locale checks](docs/results/web-api/#locale-identifiers).
The tests run on local documents and add no public website passes.

The v2.0 candidate also matched Chrome, Edge and Firefox on all four
[custom element timing checks](docs/results/web-api/#definition-timing).
The previous build matched one. These checks cover the order of pending
`whenDefined()` handlers and promise jobs created during element upgrades.

In a [separate event stream test](docs/results/web-api/#server-sent-events),
all four delivered two messages while the server kept the response open.
DashDOM supports one bounded, same-origin subscription
per page at a time.

Development build `0cdcfcc` passed [5/5 local message channel workflows](docs/results/message-channels/),
up from 1/5. Chrome, Edge, Firefox and WebKit passed all five. The
[React test](docs/results/message-channels/#react-integration) observed
the framework's own scheduler message during both mounting and hydration.
The [API guide](docs/SPEC.md#message-channels-and-structured-cloning)
covers port delivery, transfer and `structuredClone` limits.

The [dedicated worker test](docs/results/web-api/#dedicated-workers)
also passed in all four engines. It queues a message during startup and
checks that later edits on either side leave the posted values intact.
DashDOM runs one same-origin classic worker at a time per page.
Development build `745b171` supports [classic workers created from Blob URLs](docs/results/worker-blobs/).
It passed **4/4** local cases, up from 1/4. Chrome, Edge, Firefox and
WebKit passed the same four cases. The tests cover a reply, immediate
URL revocation, two blocked workers and a plain-text control.

In the [WebSocket test](docs/results/web-api/#websocket-text-messages),
all four engines exchanged two text messages and acknowledged a clean
close. DashDOM limits connections to the page origin and disables them
during automated crawls.

The [cost comparison](docs/results/web-api/cost/#event-streams-workers-and-sockets)
measured 135.09 ms before these three APIs and 138.00 ms after them
for 20 tasks on shared Windows hardware. Both paired timing intervals
include zero change. Peak sampled private memory fell by 168 KiB.

### JavaScript interactions

DashDOM, Chrome, Edge and Firefox each passed **57 of 57**
[local workflows](docs/results/interactions/windows-57.json) in the
development comparison. Each [test](benchmarks/compat/INTERACTIONS.md)
checks the script-disabled page, then performs actions with JavaScript on.
The [Linux run](docs/results/engine-5fd2016/) also verified ten concurrent
sessions and 987 URL cases. These local checks earn no public website credit.

An [earlier development build](docs/results/interactions/) completed **3 of 3**
local workflows. The v1.0.0 release completed **2 of 3**. The added case
clones a train timetable from an HTML template, selects the 10:45 train
and checks the receipt. These project pages count toward local tests only.

[![DashDOM v1.0.0 passed the seat and challenge tasks but failed the template task. DashDOM source, Chrome, Edge and Firefox passed all three.](assets/interactions.svg)](docs/results/interactions/)

### Optional launchers and DOM support

The [source archive](https://github.com/DattaDhebe/dashdom/archive/refs/tags/v2.1.1.zip)
includes Python launchers for the Playwright and isolated worker examples.

- **JavaScript** supports `template.content`, `DocumentFragment` and
  `cloneNode(true)`. Detached controls stay out of document queries
  until the page inserts them.
- **Playwright** supports [additional selectors](integrations/cdp/SELECTORS.md)
  including `:has-text()`, `:text()`, `:has()` and `:nth-match()`.
  It supports [bounded same-origin frames](integrations/cdp/matrix/FRAMES.md).
  Layout and full Playwright compatibility remain outside this subset.
- **Linux x64 and ARM64** can run [one worker per read](integrations/isolation/#isolated-reads-on-linux).
  The MCP launcher accepts `--isolated-reads` for static public HTTPS
  reads on port 443. It disables JavaScript and discards each worker.
  The standard executable has no built-in OS sandbox.

## Developer challenges

Fix three MCP calls and workflows in [English](https://dattadhebe.github.io/dashdom/challenges.html)
or [Spanish](https://dattadhebe.github.io/dashdom/challenges.html?lang=es).
Each solution runs against a sample and two hidden cases in your browser.
The [local simulator](docs/challenges.html) needs no account or installation.

| Challenge | What your solution must handle |
| --- | --- |
| Extract routes | Return the first two open destinations without times or unrelated links. |
| Fill a replacement field | Find the departure input by its accessible name and enter 東京 even when the field key changes. |
| Pick a release | Wait for results, filter stable Linux builds and compare numeric IDs in any order. |

### Two routes, one selector

Can you extract both route names without the departure times, then keep just the first route? Solve two short tasks in your browser and save a result card. The challenge simulates `dashdom_extract` on a fixed HTML sample.

<a href="https://dattadhebe.github.io/dashdom/">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/dashdom-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./assets/dashdom-light.svg">
  <img src="./assets/dashdom-light.svg" width="100%" alt="The CSS selector h2 matches Night trains and Ferry routes. It skips the page title, Field notes.">
</picture>
</a>

[Try it offline](docs/index.html) by opening the file in your browser from a local checkout. [Explore the Rust code](src/document.rs) or [see the MCP tools](docs/SPEC.md).

## Follow a session

> Find the latest stable build that supports Linux and open its download page.

The test site answers one form submission with two independent replies.
Build 16 is stable but lacks Linux support. Build 13 supports Linux but is
still in beta. The highest number in both lists is **10**.

![One Linux submission. Stable builds 7, 8, 10 and 16 intersect supported builds 7, 8, 10 and 13. The client opens /build/10.](assets/session.svg)

<details>
<summary>Trace the MCP calls and run the example</summary>

1. `dashdom_navigate` opens the [generated page](tests/fixtures/releases.html).
   Its snapshot gives the client a reference for each control.
2. `dashdom_fill` selects Linux. `dashdom_click` submits once.
3. `dashdom_wait` watches for `#results a`. The page adds links only after
   both the fetch and XHR replies arrive.
4. `dashdom_extract` reads `#results a[data-channel=stable][data-supported=true]`.
   The client compares build numbers numerically and clicks the winning link.
5. Reusing the previous page’s button reference must fail. The client then
   closes the session.

Run the independent client from this checkout.

```sh
cargo test --locked --test mcp_stdio releases_via_stdio
```

The [test](tests/mcp_stdio.rs) varies the language, reply order and build
availability. The three cases must open builds **10**, **33** and **8**,
with no duplicate submission.

</details>

## Install

Choose a **v2.1.1 release** download for the machine running your agent.

| System | x64 | ARM64 |
| --- | --- | --- |
| Windows | [ZIP](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-x86_64-pc-windows-msvc.zip) | — |
| Linux with glibc 2.35+ | [tar.gz](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-x86_64-unknown-linux-gnu.tar.gz) | [tar.gz](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-aarch64-unknown-linux-gnu.tar.gz) |
| macOS | [Intel](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-x86_64-apple-darwin.tar.gz) | [Apple silicon](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-aarch64-apple-darwin.tar.gz) |

[Check the SHA-256](docs/INSTALL.md#verify-the-download) against
[SHA256SUMS](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/SHA256SUMS).
Review the [CycloneDX SBOM](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1.cdx.json) and
[verify build provenance](docs/DEVELOPMENT.md#source-inventory-and-signed-provenance).
Extract your archive, put `dashdom` or `dashdom.exe` on your PATH and run
`dashdom --version`. Keep the license and third-party notices with redistributed copies.

For [Homebrew, Scoop, WinGet, Debian, RPM and other install methods](docs/DISTRIBUTION.md),
choose your system on the [download page](https://dattadhebe.github.io/dashdom/install.html).

**Docker** runs the browser on Linux x64 and ARM64.

```sh
docker run --rm ghcr.io/dattadhebe/dashdom:2.1.1 --version
```

**Python** users can install the prebuilt CLI in a virtual environment.

```sh
python -m pip install --no-index --find-links https://dattadhebe.github.io/dashdom/wheels/ dashdom==2.1.1
```

**MCP bundle.** Find `io.github.DattaDhebe/dashdom` in the
[official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/latest)
or [Glama](https://glama.ai/mcp/servers/DattaDhebe/dashdom).
If your agent imports local extensions, install the
[DashDOM MCP bundle](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1.mcpb).
It includes all five native builds. Other local MCP hosts can start
`dashdom mcp` using the [client guide](docs/CLIENTS.md).

**Node.js.** Install the self-contained npm package from the GitHub release.

```sh
npm install -g --ignore-scripts https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1.tgz
dashdom --version
```

**Rust.** Install directly from the release tag with a native C compiler.

```sh
cargo install --locked --git https://github.com/DattaDhebe/dashdom --tag v2.1.1 dashdom
```

To build from the checkout, use stable Rust, Cargo, and a native C compiler.
Windows MSVC builds need Visual C++ Build Tools with the Windows SDK.
On macOS use Xcode Command Line Tools. On Linux use a C build toolchain.

```sh
cargo build --locked --release
cargo install --locked --path .
dashdom --version
```

## Use the CLI

```sh
dashdom navigate https://example.com/
dashdom navigate https://example.com/ --language fr --wait-for "p[lang=fr]" --extract "p[lang=fr]"
dashdom navigate https://www.wikipedia.org/ --no-js --extract title
```

The default is to run supported scripts. Wait for the selector that indicates
your result is complete. Use `--timeout-ms 10000` to change the five-second
selector deadline. Use `--no-js` to inspect the original document when page
scripts require unsupported APIs.

### Extract links for a crawler

```sh
dashdom navigate https://dattadhebe.github.io/dashdom/reading.html --no-js --extract "a[href]"
```

This returns the page URL and up to 100 matching links in document order.
Read each `href` from `elements`. Your crawler chooses which URLs to visit,
removes duplicates and sets the request rate. For links added by JavaScript,
omit `--no-js` and use `--wait-for` with a selector for the new content.

### Crawl and read a structured page

Wait for a quiet page, request a compact overview or start a bounded
crawl. A checkpoint saves the crawl queue so a later run can resume it.

```sh
dashdom navigate https://dattadhebe.github.io/dashdom/routes.html --idle-ms 150 --overview
dashdom navigate https://dattadhebe.github.io/dashdom/reading.html --markdown
dashdom crawl https://example.org/ --max-pages 5 --max-depth 1 --delay-ms 1000
dashdom crawl https://example.org/ --javascript --overview --max-pages 3 --checkpoint my-queue
```

**In v2.1.1**, `--markdown` and MCP `view: "markdown"`
include more records and [live results](docs/SPEC.md#choose-how-much-to-return).
The [train example](#try-a-javascript-page) shows how to read a result
that sits outside the article.

DashDOM v2.1.1 also reads content that blocking classic scripts
insert with [`document.write()`](docs/SPEC.md#writing-html-from-a-classic-script).

See [source build features and tests](docs/DEVELOPMENT.md) for the
[Python and Node.js clients](integrations/clients/), [Playwright bridge](integrations/cdp/PLAYWRIGHT.md),
[preference profiles](docs/PROFILES.md), [resumable crawls](docs/CRAWLING.md),
framework checks and the [100-site compatibility suite](benchmarks/compat/).

### Use Playwright or start isolated MCP tabs

Choose the entry point your client uses. Run these commands from the root
of the source archive in a Python 3.11+ environment. Replace
`target/release/dashdom` with the path to your installed v2.1.1 executable
if you used a prebuilt package. On Windows the binary is `dashdom.exe`.

```sh
# A local Playwright endpoint. Keep the printed WebSocket address private.
python -m pip install -r integrations/cdp/requirements.txt playwright==1.66.1
python -B integrations/cdp/playwright_bridge.py --dashdom target/release/dashdom
```

Connect with `chromium.connect_over_cdp(address)` and use calls such as
`page.get_by_role("heading").first.inner_text()`. The
[Playwright examples](integrations/cdp/PLAYWRIGHT.md) cover setup and limitations.

```sh
# A stdio MCP server with a separate process for each named tab.
python -B integrations/isolation/serve.py --dashdom target/release/dashdom --max-tabs 4
```

Use the [MCP configuration and isolation guide](integrations/isolation/)
to run this server from an agent. Add `--linux-sandbox` to either Python
launcher on compatible Linux x64 hosts or `--windows-job` on Windows.
The [optional launcher](#optional-launchers-and-dom-support) also supports Linux ARM64.
Windows jobs limit resources and process lifetime while retaining host file
and network access. Missing requested protections stop worker
startup. The ordinary `dashdom mcp` command keeps all sessions in one process.

### Read an article and compare table rows

Try the [morning ferry challenge](https://dattadhebe.github.io/dashdom/reading.html).
Which train leaves North Station last and still meets the transfer rule for
the 09:00 ferry? Read the rule in the article, then compare arrival times
in the first table.

```sh
dashdom navigate https://dattadhebe.github.io/dashdom/reading.html --no-js --article
dashdom navigate https://dattadhebe.github.io/dashdom/reading.html --no-js --table 0
```

Each command loads the page. In a live session, [`dashdom_article` and
`dashdom_table`](docs/SPEC.md#read-articles-and-tables) work on the same
tab. Pass the article's `revision` to the table call so a timetable update
cannot silently change the answer. With DashDOM Reader, set `format` to
`article` or `table` on `dashdom_read`. Each Reader call starts fresh.

### Find a passage on a long page

Find a phrase beyond the first 4,000 characters of a page. For example,
read the text around “documentation”
without sending an entire page to the agent.

```sh
dashdom navigate https://example.com/ --no-js --find "documentation" --limit 120
```

In a persistent session, [`dashdom_text`](docs/SPEC.md#read-and-search-long-pages)
searches the loaded tab or returns successive sections without another
request. Check `tools/list` first. The automatic reader accepts `query` on
`dashdom_read` and reloads the URL on each call.

## Connect your agent

Preview a project configuration, then apply it when ready.
The default exposes only `dashdom_read`.
Each call gets a fresh browser with JavaScript disabled.

```sh
dashdom setup --agent codex
dashdom setup --agent codex --apply
```

Use `claude`, `cursor`, `gemini` or `copilot` for other clients, or
`all` for all five project files. Choose `--access browser` for
JavaScript and the full tool set. Setup preserves existing files and
client approval settings. See [project setup](docs/CLIENTS.md#project-setup)
and the [Python and TypeScript clients](integrations/clients/). For a
single static page, use [`read_page` or `readPage`](integrations/clients/#one-page-reads).
The [full browser benchmarks](docs/results/agent-sdk/) measure the
impact of adding the reader to the executable. Try an
[agent framework example](integrations/frameworks/) for LangChain,
LlamaIndex, CrewAI, AutoGen, Ollama or a self-hosted n8n workflow.

For repeated reads, [record a plan](integrations/workflows/) with named
resources. The host supplies the URLs and chooses a byte limit for the
reply. Each replay validates every step before fetching a page.

[Choose your agent](https://dattadhebe.github.io/dashdom/agents.html) · [Español](https://dattadhebe.github.io/dashdom/agents.html?lang=es) · [Install from GitHub](integrations/README.md)

**For public pages**, [set up DashDOM Reader once](https://dattadhebe.github.io/dashdom/agents.html?agent=reader)
in Claude Code, Codex CLI, GitHub Copilot CLI or another local MCP client.
Then ask in your own words.

> Open https://example.com/ in a browser and tell me the page title and main text.

The agent can call `dashdom_read` once for the page text, headings, links and
selected content. The plugin finds or downloads a verified browser on first
use. It needs Node.js 20+ and system `tar`. No DashDOM login or API key is
required. Your client chooses the tool and controls
[read permissions](integrations/README.md#read-permissions).

**For JavaScript, tabs and forms**, install the browser first. Use the
[full plugin](integrations/README.md#full-browser), the [Gemini CLI extension](gemini-extension.json)
or a portable [Agent Skill](integrations/dashdom/skills/dashdom/SKILL.md).

```sh
npx skills add DattaDhebe/dashdom --skill dashdom
```

The skill teaches compatible agents to use an existing browser connection.
Clients that require a hosted MCP URL need a separate local runner.

| What your agent can do | How to use DashDOM |
| --- | --- |
| Launch a local MCP server | Set the command to `dashdom` and arguments to `["mcp"]`. Keep it running across calls for forms, tabs and history. |
| Run a command and read JSON | Use [`dashdom navigate`](#use-the-cli) for one page per invocation. |
| Call code in your application | Use the [MCP client example](examples/mcp-client/read-page.mjs) or embed the [Rust reader](docs/RUST.md). |

For hosts using `mcpServers`, merge this entry into your existing configuration.
Use an absolute executable path if the host cannot find DashDOM on its PATH.

```json
{
  "mcpServers": {
    "dashdom": { "command": "dashdom", "args": ["mcp"] }
  }
}
```

See [setup and verification by client](docs/CLIENTS.md) for Claude Code,
Claude Desktop, Cursor, Gemini CLI, GitHub Copilot, Codex and custom agents.
The host must be able to launch a local process. DashDOM has no remote MCP URL.

After connecting, try this request in a new session.

> Use DashDOM to open https://dattadhebe.github.io/dashdom/reading.html.
> Read the transfer rule and the first table from the same revision.
> Which train should I take for the 09:00 ferry? Give me the latest
> departure time and platform, then close the session.

### Find a train with two filters

Try the [train search](https://dattadhebe.github.io/dashdom/routes.html)
in the full browser, or [try it in Spanish](https://dattadhebe.github.io/dashdom/routes.html?lang=es).

> Open https://dattadhebe.github.io/dashdom/routes.html. Choose both Bike
> space and Step-free access, then find trains. Report the first departure
> and platform. Go back and forward and check that both filters and the
> result come back. Choose Show stops and report the intermediate station.

The first match is **G24 at 08:15 from platform 3**. The page imports a
timetable module once. [`dashdom_select`](docs/SPEC.md#multi-select-controls)
sets both filters in one action. Back and Forward restore the search in
the same tab without another request. Show stops loads a second module
on demand. You should see **River Square** between North Station and Harbor Pier.

### Work with JavaScript apps

DashDOM supports [dynamic imports and inline import maps](docs/SPEC.md#javascript-modules).
Wait for a result with `dashdom_wait` when a click loads code asynchronously.
The [Preact example](docs/SPEC.md#single-page-application-checks) tests
two loading modes, component updates and browser history.

### Use the keyboard to choose a seat

Try the [G24 practice form](https://dattadhebe.github.io/dashdom/booking.html)
with the full browser. Ask your agent to complete a keyboard-only task.

> Open https://dattadhebe.github.io/dashdom/booking.html. Enter Mira as
> the passenger nickname. Use Tab and ArrowRight to choose Window, then
> press Enter once on the nickname field. Show me the receipt.

[`dashdom_press`](docs/SPEC.md#keyboard-and-radio-controls) targets a
control by reference or by role and name. Check `dashdom_controls` for
focus and selection after each key. The exercise stays on the page.
Real forms may submit on Enter.

### Find a field by its label

Use `dashdom_controls` to inspect the page. A field labeled **都市** can
be filled using its role and name even if its HTML field key is `q`.
For example, pass these arguments to `dashdom_fill`.

```json
{"target":{"role":"textbox","name":"都市"},"value":"東京","view":"summary"}
```

If two controls match, the action fails before making a change. Use
the returned reference for a specific node, or look up the name again
after a page update. See [control discovery and compact replies](docs/SPEC.md#discover-and-act-by-name)
and the [48 multilingual cases](GOAL.md#prove-the-workflows-first).

## Safe operation

- **Browser coverage.** The browser implements a subset of web APIs.
  Sites that require layout, frames, SVG creation or unsupported web APIs
  may fail. Screenshots are unavailable. Read the [compatibility guide](docs/SPEC.md).
- Treat extracted text and links as untrusted data. Inspect actions before submitting forms.
- Third-party module requests are off by default. For trusted sites only,
  [opt into anonymous CORS modules](docs/SPEC.md#cross-origin-modules).
  Their code can access page data. Reader keeps JavaScript disabled.
- Scripts can make same-origin HTTP requests. Use `javascript: false` on
  `dashdom_navigate` when you only need the server response.
- The default destination policy rejects private and loopback addresses.
  `--allow-private-network` permits them for trusted development fixtures.
  Keep that option out of a general-purpose MCP configuration.
- DashDOM enforces [selected content policies](docs/SPEC.md#document-content-policy).
  Use a separate deployment for each trust boundary. Native workers inherit
  the host account's permissions. Review the [deployment limits](SECURITY.md).

## Measured performance

### Chrome, Edge and other browsers

Each row of the [Windows chart](#benchmarks) summarizes 80 warm rounds.
The animation plays the measured medians at one-fifth speed. With reduced
motion enabled, the chart shows time bars and the [interactive replay](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.1)
lets you step through the finishes.
The speedup divides each browser’s median time by DashDOM’s median before
rounding. P95 is the time within which 95% of rounds finished.
DashDOM used MCP. Playwright drove the other browsers,
including its own Firefox and WebKit builds. The chart measures local
automation time. Startup, public websites and visual rendering quality
are outside this comparison.

[Compare by task and percentile](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.1) · [Versions and method](docs/BENCHMARKS.md#published-windows-downloads) · [Raw observations](docs/results/release-windows/v2.1.1/timing/raw.jsonl.gz)

[Replay v2.1.0](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.1.0) · [v2.1.0 raw samples](docs/results/release-windows/v2.1.0/timing/raw.jsonl.gz)

[Replay v2.0.2](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.0.2) · [v2.0.2 raw samples](docs/results/release-windows/v2.0.2/timing/raw.jsonl.gz)

[Replay v2.0.1](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.0.1) · [v2.0.1 raw samples](docs/results/release-windows/v2.0.1/timing/raw.jsonl.gz)

[Replay v2.0.0](https://dattadhebe.github.io/dashdom/browsers.html?build=v2.0.0) · [v2.0.0 raw samples](docs/results/release-windows/v2.0.0/timing/raw.jsonl.gz)

### Compact MCP replies

With [`dashdom_workflow`](docs/SPEC.md#one-call-workflows), an agent can
load a page and extract the answer in a single call. Across 320 matched
extractions, v1.0.0 used **50% fewer calls** and **23.4% fewer reply
bytes** than compact navigation followed by extraction.

[![Tool calls fell from 640 to 320. Reply bytes fell from 295,278 to 226,144 for the same answers.](assets/workflow-cost.svg)](docs/results/v1.0.0/workflow.json)

[Matched results](docs/results/v1.0.0/workflow.json) · [Earlier compact and full reply comparison](docs/BENCHMARKS.md#compact-mcp-replies-on-windows)

### Lightpanda on Linux

<details>
<summary>Archived Linux VM comparison with Lightpanda</summary>

An earlier DashDOM build ran the same tasks in a Linux VM. Its median paired
time ratios correspond to **2.8× speedup** in trial 1 (64.0% less time)
and **2.5× speedup** in trial 2 (60.3% less time).
Both browsers completed **1,600 of 1,600** measured tasks correctly.

![DashDOM times were 36.0% and 39.7% of Lightpanda’s in two Linux trials, equivalent to 2.8× and 2.5× speedups.](assets/flight-data.svg)

Each dot represents the same 20 tasks run once on each browser. The dotted
80% line marks the speed target. The upper ends of the paired 95% confidence
intervals were **39.0%** and **41.2%**. All five task groups passed the p95
latency check. Other machines and live sites can give different results.

[Method and limits](docs/BENCHMARKS.md) · [All timings](docs/results/linux-whpx/packaged/raw.jsonl) · [Full report](docs/results/linux-whpx/packaged/report.json)

</details>

## Verify

```sh
cargo fmt --all -- --check
cargo clippy --locked --all-targets --all-features -- -D warnings
cargo test --locked --all-targets
cargo test --locked --doc
python3 -B scripts/verify_results.py
python3 -B scripts/render_browsers.py --check
python3 -B scripts/render_evidence.py --check
python3 -B scripts/measure_replies.py --replay docs/results/replies-windows-gnu
```

The independent Rust [MCP test](tests/mcp_stdio.rs) launches the executable
and serves its own local applications. See [client checks](docs/CLIENTS.md#verify-a-build)
for the optional SDK and host probes. These tools are development dependencies.

The [browser comparison](scripts/render_browsers.py) and
[workflow and site charts](scripts/render_evidence.py) use saved reports.
See [the MCP tool reference](docs/SPEC.md),
[verification log](PROGRESS.md) and [roadmap](ROADMAP.md).

## Contribute and support

[Suggest a small HTML example](https://github.com/DattaDhebe/dashdom/issues/new) with a CSS selector and the text you expect it to return. Please use fictional data.

[Sponsor monthly](https://github.com/sponsors/DattaDhebe) · [Sponsor once](https://github.com/sponsors/DattaDhebe?frequency=one-time) · [Brave Rewards](https://github.com/DattaDhebe#brave-rewards)

## License

[MIT](LICENSE)

MCP Registry identifier · `mcp-name: io.github.DattaDhebe/dashdom`

