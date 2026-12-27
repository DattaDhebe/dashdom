# Dashdom

Dashdom is an early-stage Rust project for a fast, AI-oriented browser runtime
with a Model Context Protocol (MCP) interface. The goal is to make common
web-navigation and page-understanding tasks efficient and reliable for both
people and AI agents.

Dashdom is a project, not yet a complete browser. It does not currently render
web pages, execute JavaScript, or implement MCP. Its performance relative to
other browser runtimes has not been measured.

## Project goals

- Provide a dependable Rust API and command-line interface for browser
  automation.
- Expose navigational and page-inspection capabilities through MCP.
- Keep resource use and task latency low, with repeatable benchmarks.
- Make security boundaries, browser compatibility, and unsupported behavior
  explicit.
- Measure performance against Lightpanda using equivalent workloads and
  documented hardware and settings; do not claim a speed win without results.

## Development status

The repository currently contains only a minimal CLI scaffold. Browser
navigation, rendering, JavaScript execution, storage, and MCP are not
implemented yet.

## Build and run

Requires a current stable Rust toolchain.

```sh
cargo build
cargo run -- --help
cargo test
```

## License

Dashdom is distributed under the MIT License. See [LICENSE](LICENSE).

