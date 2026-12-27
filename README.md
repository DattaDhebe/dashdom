# Dashdom

Dashdom is an early-stage Rust headless browser prototype for AI agents. It
fetches HTTP/HTTPS pages, inspects static HTML, and exposes a small MCP server
over stdio. It is not yet a complete browser and does not execute page
JavaScript.

## Current features

- HTTP/HTTPS navigation with explicit redirect checks, DNS pinning, timeouts,
  and an 8 MiB response limit.
- HTML title/text snapshots, CSS-selector text extraction, and link following.
- Official Rust MCP SDK tools over stdio.
- Named isolated browser contexts with in-memory cookies.
- Bounded back/forward navigation history per context.
- Local/private network destinations blocked by default.

See [SPEC.md](SPEC.md) for supported behavior and security boundaries,
[ROADMAP.md](ROADMAP.md) for implementation status, and
[BENCHMARKS.md](BENCHMARKS.md) for the comparison protocol. Dashdom has not
been benchmarked against Lightpanda; no performance advantage is claimed.

## Build and use

Requires a current stable Rust toolchain.
On Windows, the MSVC Rust target also requires the Visual C++ build tools and
Windows SDK. GitHub Actions covers Windows, Linux, and macOS builds.

```sh
cargo build --release
cargo test
cargo run -- navigate https://example.com
cargo run -- mcp
```

Private/local destination access requires the explicit unsafe opt-in:

```sh
cargo run -- --allow-private-network navigate http://127.0.0.1:8000/
```

MCP client configuration:

```json
{
  "mcpServers": {
    "dashdom": {
      "command": "dashdom",
      "args": ["mcp"]
    }
  }
}
```

Do not pass `--allow-private-network` to an MCP server used with untrusted
pages or callers.

## License

Dashdom is distributed under the MIT License. See [LICENSE](LICENSE).

