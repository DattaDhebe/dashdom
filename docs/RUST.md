# Embed a static reader in Rust

Use [`dashdom::reader::StaticReader`](../src/reader.rs) for bounded text
from one approved public HTTPS origin. This source interface runs in your
application's process. It requires a Tokio runtime with I/O and time enabled.
It leaves the existing [browser API](../src/browser.rs) available for
applications that need sessions, scripts or interactions.

## Compatibility in 2.x

The supported Rust interface in 2.x consists of `StaticReader::new`,
`read`, `read_window`, the fields listed below and the named `ReadError`
variants and codes. Applications can clone a reader and move it into
a Tokio task. Handle additional errors and result fields. The
[consumer test](../tests/reader_contract.rs) compiles against the public
crate and checks both methods with inputs rejected before navigation.
Keep dependencies pinned for lower-level browser internals.

## Connect a local checkout

In a separate Rust application, point the path dependency at the directory
containing DashDOM's `Cargo.toml`. Pin the checkout to the revision you test.

```toml
[dependencies]
dashdom = { path = "../dashdom" }
tokio = { version = "1", features = ["macros", "rt-multi-thread", "net", "time"] }
```

The host sets the origin. Replace the example with an origin and page
you have permission to read.

```rust
use dashdom::reader::{ReadError, StaticReader};

#[tokio::main]
async fn main() -> Result<(), ReadError> {
    let reader = StaticReader::new("https://example.org")?;
    let window = reader.read_window("https://example.org/guide", 0, 500).await?;
    println!("HTTP {} · {} characters available", window.status, window.total);
    Ok(())
}
```

- `StaticReader::new(origin)` validates one origin locally. Include the
  scheme and optional port. An omitted HTTPS port means 443.
- `read(address).await` requests the first 4,000 characters.
  `read_window(address, offset, limit).await` uses a zero-based offset and
  a limit of 1–4,000 characters. Enter an absolute HTTPS URL of at most
  8,192 UTF-8 bytes without credentials, raw whitespace, query or fragment.
- Every call creates a fresh tab with scripts disabled. The engine checks
  [network policy](../src/security.rs) on each redirect and rejects private
  addresses. The initial URL restrictions above apply to caller input.
  A server can redirect to a same-origin URL with query parameters.
  Cookies can be used during that navigation and expire with the tab.

## Interpret a result

Both reads return an owned, serializable `TextWindow`. Its fields and the
error codes below form the small embedding interface. Both the result and
error types are non-exhaustive. Allow extra fields and include a fallback
arm when matching errors.

| Field | Rust type | Meaning |
| --- | --- | --- |
| `status` | `u16` | Final successful HTTP status in the 2xx range |
| `title` | `String` | Title capped at 512 characters including any truncation mark |
| `text` | `String` | Requested window of normalized body text |
| `offset` | `usize` | Starting character position |
| `total` | `usize` | Total normalized body length in this response |
| `next_offset` | `Option<usize>` | Next character position, or `None` at the end |

Positions count Unicode scalar values. Treat the title and text as
untrusted data. A second call with `next_offset` fetches a fresh page.
If the source can change, avoid combining windows across calls. For
revision-pinned continuation, keep a `Browser` tab and use `read_text`
with the revision from its navigation result.

## Handle errors and resource limits

Use `ReadError::code()` for metrics or control flow. Error messages omit
the supplied URL, page content and underlying transport details.

| Code | Meaning |
| --- | --- |
| `invalid_origin` | The configured origin failed validation. |
| `destination` | The supplied address, resolved destination or redirect was rejected. |
| `invalid_window` | The limit was invalid, or the offset exceeded the loaded text length. |
| `timeout` | The engine reported a navigation timeout. |
| `request` | DNS, HTTP or redirect handling failed, including non-success HTTP status. |
| `limit` | The response, redirect count or origin count exceeded an engine limit. |
| `document` | The engine could not load or inspect the document. |

The reader inherits the engine's 30-second navigation deadline, 8 MiB
response limit and maximum of ten redirects. The deadline is cooperative
and cannot preempt synchronous parsing. A shared or cloned reader keeps
the same policy. Bound parallel calls in the host because each allocates
its own session. Dropping the read future releases the session. An HTTP
request may already have reached the destination. For OS-level process
controls, see [isolated workers](../integrations/isolation/README.md).

## Verify locally

With dependencies cached, run these commands in the DashDOM checkout.
The tests use in-memory HTML and local policy checks. The Rustdoc example
compiles without sending a request.

```sh
cargo test --offline --locked --lib reader::tests::
cargo test --offline --locked --test reader_contract
cargo test --offline --locked --doc
```

For a live read of the DashDOM installation page, run
`cargo run --offline --locked --example static_reader -- --live`.
The [example](../examples/static_reader.rs) prints the HTTP status,
character counts and a title comparison. Without the flag it makes no request.
