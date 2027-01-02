# DashDOM

![DashDOM. An orange paper swift flies over a mountain range at sunrise.](assets/dashdom.svg)

Get the value a page computes with JavaScript from one local executable.
DashDOM runs scripts in QuickJS and returns the updated DOM as JSON or
Markdown. Use the CLI for a crawler, connect an agent over MCP or embed
the [Rust library](docs/RUST.md). Free under the [MIT license](LICENSE).
No Chrome installation, API key or model account required.

## Install

**Native Windows x64** · [Download v2.2.0 ZIP](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-x86_64-pc-windows-msvc.zip) · [Linux](docs/INSTALL.md) · [macOS](docs/INSTALL.md) · [All packages](docs/DISTRIBUTION.md)

In PowerShell, open the download folder and verify the [published checksum](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/SHA256SUMS) before extracting.

```powershell
$zip = "dashdom-2.2.0-x86_64-pc-windows-msvc.zip"
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne "6f78b4f1ee16738f1e27e7c9e26bbe1ca0e27ccc56f336cee7769fba4a534354") { throw "Unexpected ZIP" }
Expand-Archive $zip -DestinationPath dashdom-2.2.0
Set-Location dashdom-2.2.0
.\dashdom.exe --version
```

### Try a JavaScript page

Find the first train with bike space and step-free access. Use `.\dashdom.exe` in the extracted folder or `dashdom` on PATH.

```sh
dashdom navigate "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free" --markdown
# G24 · 08:15 → 08:45 · Platform 3
```

Add `--no-js` and the result stays at `Loading timetable…`. [Compare both CLI and agent replies](docs/results/launch/train/windows-x64.json).
[See why the result once disappeared](docs/TRAIN_RESULT.md) · [Windows walkthrough](docs/WINDOWS_TRAIN.md)

Choose a graphical browser for screenshots, layout, canvas or interactions that depend on pixel positions.

[Connect an agent](#connect-your-agent) · [Compatibility](#website-compatibility) · [Benchmarks](#benchmarks) · [Install guide](docs/INSTALL.md) · [Source](src/) · [Interactive demo](https://dattadhebe.github.io/dashdom/)

## Connect your agent

Preview the project configuration first. Apply only the access your project needs.

```sh
dashdom setup --agent codex
dashdom setup --agent codex --apply
```

The default Reader exposes `dashdom_read` for a fresh, script-free page. To run the
train example, preview the full browser in a separate project with
`dashdom setup --agent codex --access browser`. Add `--apply` to save that choice.
Ask the agent to navigate to the train URL and extract `#result` from the same tab.
The client controls approval. Treat page content as untrusted.

[Claude Code, Cursor, Copilot and Gemini](docs/CLIENTS.md#project-setup) · [Other MCP hosts](integrations/README.md) · [Frameworks](integrations/frameworks/) · [Official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.DattaDhebe%2Fdashdom/versions/latest)

The development adapters include an [opt-in Hermes and LangChain tool](integrations/frameworks/SCRIPTED.md).
The [agent-browser trial](integrations/frameworks/AGENT_BROWSER.md) lists the seven working operations and three gaps.

## Use the CLI

### Extract links for a crawler

```sh
dashdom navigate https://dattadhebe.github.io/dashdom/reading.html --no-js --extract "a[href]"
```

Read each `href` from `elements`. Omit `--no-js` for links added by scripts.
[CLI and MCP reference](docs/SPEC.md) · [Crawl guide](docs/CRAWLING.md) · [Python and Node](integrations/clients/)

### Does this page need JavaScript?

The [optional workflow](integrations/dashdom/README.md) compares one approved
page with its original HTML. Run from this checkout with v2.2.0 on PATH.

```sh
python -B integrations/dashdom/needs_javascript.py --approved-example train
```

The result is `observed_only_after_scripts`. For a positive static control,
use `--approved-example install`. Treat a blocked or failed read as inconclusive.

## Website compatibility

| Question | What was measured |
| --- | --- |
| Does the agent get the expected text? | [v2.1.1 passed 64/64](docs/results/v2.1.1/) on eight URLs, two read modes and four rounds. Five URLs are DashDOM documentation. |
| Does that generalize to other sites? | The separate [100-page audit](docs/results/web-reads/) reports successful, partial and failed reads. It does not establish 90% compatibility. |
| Can I use Playwright? | [116/117 operations](docs/results/release-windows/v2.1.1/playwright.json) passed in Python and Node on Windows. The bridge withholds protected attributes. [Supported operations](integrations/cdp/PLAYWRIGHT.md) · [20 separate development checks](docs/results/launch/playwright/) |

[Compare release and development evidence](docs/EVIDENCE.md) · [Public pilot status](docs/results/launch/pilot/)

The public pilot remains offline. The latest checks enforce request limits
before browser reads, replay matched requests and pacing across three engines,
reject reused review and rehearsal evidence, and require a 60-second site
cooldown after rehearsal. All 30 public pilot slots remain untested pending an
independent reviewer, an approved isolated Linux collector and matching
Lightpanda request controls. See the [launch review](docs/LAUNCH.md#evidence-still-needed)
for the recorded checks and remaining gates.

## Stable CLI and MCP

The [2.x contract](docs/STABILITY.md) covers the core CLI and MCP interfaces.
Use the [matching release source](https://github.com/DattaDhebe/dashdom/tree/v2.2.0)
for optional helpers. [Development results](PROGRESS.md) can describe changes made after v2.1.1.

## Benchmarks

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

[Compare previous runs](docs/BENCHMARKS.md) · [Workload and checks](benchmarks/) · [Historical measurements](https://dattadhebe.github.io/dashdom/history.html)

## Developer challenges

Try [the English tasks](https://dattadhebe.github.io/dashdom/challenges.html)
or [los retos en español](https://dattadhebe.github.io/dashdom/challenges.html?lang=es).
[Practice selectors](https://dattadhebe.github.io/dashdom/#challenge) · [Watch the benchmark race](https://dattadhebe.github.io/dashdom/race.html).

## Browser architecture

[![How DashDOM routes CLI, MCP and Playwright requests to the Rust browser engine](assets/architecture.svg)](docs/ARCHITECTURE.md)

## Follow a session

[Trace a single form submission](docs/PROJECT_NOTES.md#follow-a-session) through two asynchronous responses.

![One submission matches build 10.](assets/session.svg)

## Safe operation

Keep private networking off for public pages. Isolate untrusted scripts and
use separate processes for unrelated clients. The default executable runs
QuickJS in process. [Deployment limits and private reporting](SECURITY.md)

## Verify

```sh
cargo test --locked --all-targets
python -B scripts/check_integrations.py
python -B scripts/compare_windows_releases.py --readme README.md
```

[Build and test](docs/DEVELOPMENT.md) · [Launch review](docs/LAUNCH.md) · [Release checks and worked examples](docs/PROJECT_NOTES.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

## Contribute and support

[Contribution guide](CONTRIBUTING.md) · [Starter cases](docs/STARTER_ISSUES.md) · [Use the extraction action](examples/action-consumer/)

[Report a small reproducible example](https://github.com/DattaDhebe/dashdom/issues/new)
with fictional data. [Sponsor](https://github.com/sponsors/DattaDhebe) · [Brave Rewards](https://github.com/DattaDhebe#brave-rewards)

## License

[MIT](LICENSE)

MCP Registry identifier · `mcp-name: io.github.DattaDhebe/dashdom`

<a id="a-fast-lightweight-browser-engine-for-automation-crawling-and-ai-agents-javascript-execution-no-graphical-rendering"></a>
<a id="memory-use-with-500-javascript-tabs"></a>
<a id="earlier-trials"></a>
<a id="opening-ten-javascript-sessions-together"></a>
<a id="earlier-packaged-releases"></a>
<a id="startup-on-six-platforms"></a>
<a id="new-in-v211"></a>
<a id="earlier-v210-checks"></a>
<a id="earlier-v202-checks"></a>
<a id="earlier-v201-checks"></a>
<a id="earlier-v200-checks"></a>
<a id="earlier-v190-checks"></a>
<a id="earlier-v180-checks"></a>
<a id="earlier-v170-checks"></a>
<a id="earlier-v160-checks"></a>
<a id="earlier-v150-checks"></a>
<a id="earlier-v140-checks"></a>
<a id="earlier-v130-checks"></a>
<a id="earlier-v121-checks"></a>
<a id="earlier-v110-checks"></a>
<a id="browser-capabilities"></a>
<a id="javascript-and-markdown-over-mcp"></a>
<a id="keeping-the-right-text-selected"></a>
<a id="reading-a-transcript-when-playback-is-unavailable"></a>
<a id="reading-an-inline-frame"></a>
<a id="reading-a-departure-in-local-time"></a>
<a id="reading-a-timetable-from-binary-data"></a>
<a id="updating-a-server-rendered-web-component"></a>
<a id="loading-data-with-angular-and-updating-a-lit-template"></a>
<a id="reading-a-govuk-service-menu"></a>
<a id="reading-content-after-a-vue-transition"></a>
<a id="parsing-html-with-jquery"></a>
<a id="public-reads-with-javascript"></a>
<a id="static-html-from-100-public-sites"></a>
<a id="web-api-comparisons"></a>
<a id="javascript-interactions"></a>
<a id="optional-launchers-and-dom-support"></a>
<a id="two-routes-one-selector"></a>
<a id="crawl-and-read-a-structured-page"></a>
<a id="use-playwright-or-start-isolated-mcp-tabs"></a>
<a id="read-an-article-and-compare-table-rows"></a>
<a id="find-a-passage-on-a-long-page"></a>
<a id="find-a-train-with-two-filters"></a>
<a id="work-with-javascript-apps"></a>
<a id="use-the-keyboard-to-choose-a-seat"></a>
<a id="find-a-field-by-its-label"></a>
<a id="measured-performance"></a>
<a id="chrome-edge-and-other-browsers"></a>
<a id="compact-mcp-replies"></a>
<a id="lightpanda-on-linux"></a>

[Find the full set of earlier results and examples in the project notes.](docs/PROJECT_NOTES.md)
