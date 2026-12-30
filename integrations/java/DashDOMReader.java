package org.dashdom;

import java.io.IOException;
import java.net.URI;
import java.net.URISyntaxException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** One static text read per native DashDOM process. Requires Java 17 or newer. */
public final class DashDOMReader {
    private static final int MAX_BYTES = 256 * 1024;
    private final Path executable;
    private final URI origin;
    private final long timeoutNanos;

    /** All three arguments are chosen by the host, independently of any page URL. */
    public DashDOMReader(Path executable, String origin, Duration timeout) {
        if (!executable.isAbsolute() || !Files.isRegularFile(executable) || !Files.isExecutable(executable)) {
            throw new IllegalArgumentException("Expected an absolute path to the trusted DashDOM executable");
        }
        if (timeout.compareTo(Duration.ofMillis(1)) < 0 || timeout.compareTo(Duration.ofMinutes(2)) > 0) {
            throw new IllegalArgumentException("Expected a deadline between 1 ms and 120 s");
        }
        this.executable = executable;
        this.origin = https(origin, 2048);
        if (!this.origin.getRawPath().isEmpty() && !this.origin.getRawPath().equals("/")) {
            throw new IllegalArgumentException("The configured origin cannot contain a path");
        }
        this.timeoutNanos = timeout.toNanos();
    }

    private static URI https(String value, int maxLength) {
        if (value != null && value.length() <= maxLength) {
            try {
                URI uri = new URI(value);
                if ("https".equalsIgnoreCase(uri.getScheme()) && uri.getHost() != null
                        && uri.getRawUserInfo() == null && !uri.getRawAuthority().contains("%")
                        && !uri.getRawAuthority().endsWith(":") && uri.getPort() != 0 && uri.getPort() <= 65535
                        && uri.getRawQuery() == null && uri.getRawFragment() == null
                        && StandardCharsets.UTF_8.newEncoder().canEncode(value)
                        && uri.toASCIIString().length() <= maxLength) {
                    return uri;
                }
            } catch (URISyntaxException ignored) {
                // Do not include a caller's URL in an exception.
            }
        }
        throw new IllegalArgumentException("Expected HTTPS without credentials, query or fragment");
    }

    private static int port(URI uri) {
        return uri.getPort() == -1 ? 443 : uri.getPort();
    }

    List<String> command(String url, int offset, int limit) {
        URI target = https(url, 8192);
        if (!origin.getHost().equalsIgnoreCase(target.getHost()) || port(origin) != port(target)) {
            throw new IllegalArgumentException("URL is outside the configured HTTPS origin");
        }
        if (offset < 0 || limit < 1 || limit > 4000) {
            throw new IllegalArgumentException("Expected a nonnegative offset and a limit of 1 to 4000");
        }
        return List.of(executable.toString(), "--https-only", "--allow-origin", origin.toASCIIString(),
                "navigate", target.toASCIIString(), "--no-js", "--text",
                "--offset", Integer.toString(offset), "--limit", Integer.toString(limit));
    }

    /** Return the native JSON object as UTF-8 text, without parsing its fields. */
    public String read(String url) throws IOException, InterruptedException, TimeoutException {
        return read(url, 0, 4000);
    }

    /** Each offset fetches a fresh document. Offsets count normalized Unicode scalar values. */
    public String read(String url, int offset, int limit) throws IOException, InterruptedException, TimeoutException {
        ProcessBuilder launch = new ProcessBuilder(command(url, offset, limit))
                .redirectError(ProcessBuilder.Redirect.DISCARD);
        if (Thread.interrupted()) {
            throw new InterruptedException();
        }
        long deadline = System.nanoTime() + timeoutNanos;
        return collect(launch.start(), deadline);
    }

    /** A nonzero CLI exit code. No page content or raw stderr is attached. */
    public static final class ExitException extends IOException {
        private static final long serialVersionUID = 1L;
        private final int status;

        private ExitException(int status) {
            super("DashDOM exited with status " + status);
            this.status = status;
        }

        public int status() {
            return status;
        }
    }

    private static long remaining(long deadline) throws TimeoutException {
        long nanos = deadline - System.nanoTime();
        if (nanos <= 0) {
            throw new TimeoutException("DashDOM deadline expired");
        }
        return nanos;
    }

    static String collect(Process child, long deadline) throws IOException, InterruptedException, TimeoutException {
        // Drain stdout while the process runs. A full pipe must not block waitFor().
        FutureTask<byte[]> output = new FutureTask<>(() -> {
            try (var stream = child.getInputStream()) {
                return stream.readNBytes(MAX_BYTES + 1);
            }
        });
        try (Running running = new Running(child, new Thread(output, "DashDOM stdout"))) {
            running.start();
            byte[] bytes = output.get(remaining(deadline), TimeUnit.NANOSECONDS);
            if (bytes.length > MAX_BYTES) {
                throw new IOException("DashDOM output exceeds 256 KiB");
            }
            if (!child.waitFor(remaining(deadline), TimeUnit.NANOSECONDS)) {
                throw new TimeoutException("DashDOM deadline expired");
            }
            remaining(deadline);
            if (child.exitValue() != 0) {
                throw new ExitException(child.exitValue());
            }
            String json = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString().strip();
            if (!json.startsWith("{") || !json.endsWith("}")) {
                throw new IOException("Expected a DashDOM JSON object");
            }
            remaining(deadline);
            return json;
        } catch (ExecutionException failure) {
            throw new IOException("Could not read DashDOM stdout", failure.getCause());
        }
    }

    // Try-with-resources keeps a timeout or interruption as the primary error
    // if cleanup also fails. The reader owns its pipe until the process exits.
    private record Running(Process child, Thread reader) implements AutoCloseable {
        void start() throws IOException {
            reader.setDaemon(true);
            reader.start();
            child.getOutputStream().close();
        }

        @Override
        public void close() throws IOException {
            if (child.isAlive()) {
                child.destroyForcibly();
            }
            try {
                if (!child.waitFor(2, TimeUnit.SECONDS)) {
                    throw new IOException("Could not confirm DashDOM process exit");
                }
                reader.join(1000);
                if (reader.isAlive()) {
                    throw new IOException("DashDOM output reader did not finish");
                }
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                throw new IOException("Interrupted during DashDOM cleanup", interrupted);
            }
        }
    }
}
