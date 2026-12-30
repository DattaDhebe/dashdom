# Read static page text from Go

This source integration needs Go 1.22 or later and a trusted native DashDOM
executable. It uses the Go standard library. Importing the package and
creating a client start no process and make no network requests. The
executable is supplied separately.

## Use the local module

If your Go application is a sibling of the DashDOM checkout, add these
lines to the application's `go.mod`. Adjust the relative path as needed.
The local replacement lets you use the source without a registry release.

```go
require github.com/DattaDhebe/dashdom/integrations/go v0.0.0

replace github.com/DattaDhebe/dashdom/integrations/go => ../dashdom/integrations/go
```

Choose the binary and origin in trusted host code. Calling `Read` below
makes a real request. Use a public page you have permission to read.

```go
package main

import (
    "context"
    "fmt"
    "log"
    "time"

    dashdom "github.com/DattaDhebe/dashdom/integrations/go"
)

func main() {
    c := dashdom.Client{
        Binary:  "/absolute/path/to/dashdom",
        Origin:  "https://example.org",
        Timeout: 10 * time.Second,
    }
    page, err := c.Read(context.Background(), "https://example.org/", 800)
    if err != nil {
        log.Fatal(err)
    }
    fmt.Printf("Normalized page length: %d code points\n", page.Total)
}
```

Use the absolute path to `dashdom.exe` on Windows. Each call starts one
fresh `navigate --no-js --text` process with `--https-only` and a single
`--allow-origin`. It uses no shell, storage profile or automatic retry.
Native private-address checks stay on. Same-origin redirects may make
additional requests. The Go code rechecks the returned URL.

## Read contract

- `Read(ctx, address, limit)` accepts 1–4,000 Unicode code points. `Page.URL`
  is the reported final URL, `Page.Text` is the normalized prefix and
  `Page.Total` is the full normalized length. The CLI text view does not
  report HTTP status. JavaScript-dependent content may be missing.
- Supply one HTTPS origin with an optional trailing slash. Use an ASCII DNS
  name, punycode, canonical IPv4 or bracketed IPv6. The host and effective
  port must match. Omitted port and port 443 are equivalent. Origins and
  addresses are limited to 8,192 UTF-8 bytes each. Credentials, raw
  whitespace, backslashes, queries and fragments are rejected, including on
  the returned URL. A redirect may already have been followed by that point.
- The default deadline is 30 seconds. A positive timeout may be at most
  70 seconds. An earlier context deadline wins. Cancellation asks the OS to
  kill the direct child. Go waits for that child and uses a one-second
  `WaitDelay` to bound lingering pipe copies. Process creation and OS
  termination can add time. This client provides no process-tree sandbox.
- Standard output is capped at 64 KiB and standard error at 4 KiB. Overflow
  cancels the command. Errors return an empty page. Use `errors.Is` with
  `context.Canceled`, `context.DeadlineExceeded`, `ErrInput`, `ErrPolicy`,
  `ErrOutput`, `ErrBrowser` or `ErrResponse`. Child output is excluded
  from errors. `ErrPolicy` requires a native policy diagnostic.
- The URL appears in process arguments. Keep secrets out of the path.
  Returned text and URLs can contain sensitive or untrusted data. The CLI
  text view does not use the [MCP reader's](../../docs/SPEC.md#native-reader)
  additional page projection.

## Verify offline

From this directory, use an installed toolchain. The default tests run the
test executable as a fake browser. They check the actual argument list,
Unicode bounds, rejection of malformed responses, output caps and cancellation.

```sh
GOWORK=off GOTOOLCHAIN=local GOPROXY=off go test -count=1 -timeout=60s -v ./...
```

To include the native check, set `DASHDOM_TEST_BINARY` to the trusted
absolute path before running the tests. The test passes an HTTPS loopback
literal that DashDOM rejects while validating the origin, before navigation.
It checks the native policy diagnostic. It does not test a public website
or a successful native page fetch.
