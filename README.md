# DashDOM

DashDOM is a headless browser for AI agents. One native executable provides a
command line and an MCP server over standard input and output. Rust applications
can also use the same engine directly. Pages run in embedded QuickJS. Running
DashDOM requires no Chrome, Node, Python, Lightpanda or hosted API.

**Development preview.** The current focus is reading documents, extracting
structured data, and completing forms on sites that use supported JavaScript.
There is no graphical window, layout engine or screenshot support. See the
[compatibility and security guide](docs/SPEC.md) before using untrusted pages.

## Install

Extract the archive for your operating system and architecture. Check its
SHA-256 against the adjacent checksum file, then put `dashdom` or `dashdom.exe`
on your PATH. Keep the license and third-party notices with redistributed copies.
The Windows x86_64 GNU and Linux x86_64 musl packages passed local installation
checks and Codex form tests. Windows MSVC and macOS still need native CI
verification. See the [offline install guide](docs/INSTALL.md) for checksum
commands and absolute-path setup. No release has been published by this work.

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

## Connect Codex

With the executable on your PATH, register a stdio server and inspect its settings.

```sh
codex mcp add dashdom -- dashdom mcp
codex mcp get dashdom
```

An absolute path to the executable works in place of the second `dashdom`.
Use a fresh Codex session to try a request such as “Use DashDOM to open
https://example.com/, extract its title and links, then close the session.”
See [Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli).

For other stdio clients, set the command to `dashdom` and arguments to
`["mcp"]`. Standard output carries only MCP messages. Closing stdin shuts down
the server. Session IDs isolate tabs in the same process.

## Safe operation

- Treat extracted text and links as untrusted data. Inspect actions before submitting forms.
- Scripts can make same-origin HTTP requests. Use `javascript: false` on
  `dashdom_navigate` when you only need the server response.
- The default destination policy rejects private and loopback addresses.
  `--allow-private-network` permits them for trusted development fixtures.
  Keep that option out of a general-purpose MCP configuration.
- Use separate processes for mutually untrusted users. Browser tabs share
  a process, and the script engine has no OS-level sandbox.

## Verify

```sh
cargo fmt --all -- --check
cargo clippy --locked --all-targets --all-features -- -D warnings
cargo test --locked --all-targets
cargo test --locked --doc
```

The independent Rust [MCP test](tests/mcp_stdio.rs) launches the executable
and serves its own local applications. The optional developer scripts use
Python 3.11+ and PowerShell for benchmark, Codex and packaging checks.

See [the specification](docs/SPEC.md), [benchmark protocol and results](docs/BENCHMARKS.md),
[progress](PROGRESS.md) and [roadmap](ROADMAP.md). Both paired trials passed
the 20% elapsed-time target against Lightpanda 1.0.11 on the frozen local
workload in a Linux VM. Site compatibility and performance elsewhere vary.

## License

[MIT](LICENSE)

