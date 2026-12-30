# Read a public HTTPS page from Java

`DashDOMReader` is a Java 17+ source client with no library dependencies.
Each call starts one trusted local DashDOM executable and returns the
[CLI text window](../../src/document/text.rs) as a JSON string. Use it
for public, static page text. It has no persistent tabs or browser actions.

## Use the client

Copy [DashDOMReader.java](DashDOMReader.java) to
`src/main/java/org/dashdom/` in your application or compile it directly
with `javac`. Supply an absolute path to the native executable. Keep the
binary path, allowed origin and deadline in host configuration. Replace
the example destination with one you have permission to read.

```java
import java.nio.file.Path;
import java.time.Duration;
import org.dashdom.DashDOMReader;

public class Example {
    public static void main(String[] args) throws Exception {
        var reader = new DashDOMReader(Path.of(args[0]), "https://example.org",
                                       Duration.ofSeconds(15));
        String json = reader.read("https://example.org/", 0, 500);
        System.out.println(json);
    }
}
```

The native command uses separate arguments for `--https-only`,
`--allow-origin`, `navigate`, the URL, `--no-js`, `--text`, `--offset` and
`--limit`. The client never invokes a shell or retries a request. Native
private-network restrictions stay enabled, including on redirects.

- Supply one HTTPS origin with an optional port. The URL must have the
  same host and effective port. Use ASCII hostnames or punycode. The
  client excludes credentials, query strings and fragments. Public URL
  paths can appear in process listings. Keep sensitive data out of them.
- `read(url)` requests the first 4,000 normalized characters.
  `read(url, offset, limit)` accepts a nonnegative offset and a limit
  of 1–4,000 Unicode scalar values. The CLI returns `url`, `text`,
  `revision`, `offset`, `total`, `next_offset` and `match_offset`.
  It omits the HTTP status. Each call reloads the page, so the contents
  can change between offsets.
- The reader caps stdout at 256 KiB, checks UTF-8 and the outer braces,
  and discards stderr. Use your application's JSON parser to validate
  fields. Treat all page content as untrusted.

## Handle a failure

Invalid settings or URLs raise `IllegalArgumentException`. A nonzero
process exit raises `DashDOMReader.ExitException`. Its `status()` is the
CLI exit code. Handle other I/O and output errors as `IOException`.

The host deadline accepts 1 ms to 120 seconds. It starts before process
launch and covers output and exit. Java cannot interrupt the operating
system's process creation call. On `TimeoutException` or
`InterruptedException` the client stops the child. Cleanup allows up to
two more seconds for exit and one for the output thread. Check
`getSuppressed()` for secondary cleanup failures. Bound simultaneous calls
in the host since each read uses a process and one output thread.

## Run offline checks

From the repository root, create the directory `target/java-classes`.
Run these commands with JDK 17 or newer.

```sh
javac --release 17 -encoding UTF-8 -Xlint:all -Werror -d target/java-classes integrations/java/DashDOMReader.java integrations/java/DashDOMReaderTest.java
java -cp target/java-classes org.dashdom.DashDOMReaderTest
```

The tests use local Java subprocesses for large replies, nonzero exits,
invalid output, deadlines, interruption and process cleanup. To include
the native policy check, pass the trusted binary as the final argument.
Append `.exe` on Windows.

```sh
java -cp target/java-classes org.dashdom.DashDOMReaderTest target/release/dashdom
```

The native case supplies an HTTPS loopback literal that DashDOM rejects
while validating the origin. It makes no live request and does not
exercise a successful public page load.
