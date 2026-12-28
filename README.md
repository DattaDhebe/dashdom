![DashDOM, a headless browser for AI agents. An orange paper swift flies over a mountain range at sunrise.](assets/dashdom.svg)

**DashDOM is a standalone browser for AI agents.** Open a page, fill a form
and read the result after JavaScript updates the page. Connect your agent
over local MCP, run the JSON CLI or embed the Rust library. The executable
includes QuickJS and runs without a model account, API key or separate browser.

[Install](#install) · [Connect your agent](#connect-your-agent) · [Follow a session](#follow-a-session) · [See the measurements](#measured-performance) · [Rust API](src/lib.rs)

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

Windows x64, Linux x64 and Apple silicon Macs passed the
[v1 installation checks](PROGRESS.md#hosted-ci). For the new control and
reply options, build this checkout or use a matching CI revision. To try a preview build,
open a successful [CI run](https://github.com/DattaDhebe/dashdom/actions/workflows/ci.yml),
download the `dashdom-*` artifact for your platform and unzip it. GitHub keeps
these artifacts for seven days. You can also build from source below.

Check the enclosed archive's SHA-256 against the adjacent checksum file.
Extract the archive and put `dashdom` or `dashdom.exe` on your PATH.
Keep the license and third-party notices with redistributed copies.
See the [offline install guide](docs/INSTALL.md) for checksum commands and
absolute-path setup. The [verification log](PROGRESS.md) lists tested
platforms and unpublished packages.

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

## Connect your agent

| What your agent can do | How to use DashDOM |
| --- | --- |
| Launch a local MCP server | Set the command to `dashdom` and arguments to `["mcp"]`. Keep it running across calls for forms, tabs and history. |
| Run a command and read JSON | Use [`dashdom navigate`](#use-the-cli) for one page per invocation. |
| Call code in your application | Use the [MCP client example](examples/mcp-client/read-page.mjs) or embed the [Rust API](src/lib.rs). |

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

> Use DashDOM to open https://example.com/, return the title and link
> destinations, then close the session.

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

- **Development preview.** The browser implements a subset of web APIs.
  Sites that require layout, frames, module scripts or third-party scripts
  may fail. Screenshots are unavailable. Read the [compatibility guide](docs/SPEC.md).
- Treat extracted text and links as untrusted data. Inspect actions before submitting forms.
- Scripts can make same-origin HTTP requests. Use `javascript: false` on
  `dashdom_navigate` when you only need the server response.
- The default destination policy rejects private and loopback addresses.
  `--allow-private-network` permits them for trusted development fixtures.
  Keep that option out of a general-purpose MCP configuration.
- Use separate processes for mutually untrusted users. Browser tabs share
  a process, and the script engine has no OS-level sandbox.

## Measured performance

On 20 local MCP tasks, opt-in compact replies used **53.8% fewer response
bytes** in each Windows trial than the v1 defaults. The number of calls
stayed the same. [See the measurements and startup overhead](docs/BENCHMARKS.md#compact-mcp-replies-on-windows).

The earlier v1 build ran the same tasks in a Linux VM and took **64.0% less elapsed time**
in trial 1 and **60.3% less** in trial 2 by the median paired block ratio.
Both browsers completed **1,600 of 1,600** measured tasks correctly.

![80 paired blocks plotted against Lightpanda 1.0.11 at 100%. Median DashDOM time was 36.0% and 39.7% of Lightpanda’s time. Lower is faster.](assets/flight-data.svg)

Each dot represents the same 20 tasks run once on each browser. The dotted
80% line marks the speed target. The upper ends of the paired 95% confidence
intervals were **39.0%** and **41.2%**. All five task groups passed the p95
latency check. Other machines and live sites can give different results.

[Method and limits](docs/BENCHMARKS.md) · [All timings](docs/results/linux-whpx/packaged/raw.jsonl) · [Full report](docs/results/linux-whpx/packaged/report.json)

## Verify

```sh
cargo fmt --all -- --check
cargo clippy --locked --all-targets --all-features -- -D warnings
cargo test --locked --all-targets
cargo test --locked --doc
python3 -B scripts/verify_results.py
python3 -B scripts/measure_replies.py --replay docs/results/replies-windows-gnu
```

The independent Rust [MCP test](tests/mcp_stdio.rs) launches the executable
and serves its own local applications. See [client checks](docs/CLIENTS.md#verify-a-build)
for the optional SDK and host probes. These tools are development dependencies.

The [benchmark graphic](scripts/render_benchmark.py) is generated from
the saved report. See [the MCP tool reference](docs/SPEC.md),
[verification log](PROGRESS.md) and [roadmap](ROADMAP.md).

## License

[MIT](LICENSE)

