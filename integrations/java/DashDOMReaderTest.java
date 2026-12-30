package org.dashdom;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Offline checks using only the JDK and, optionally, a trusted local DashDOM binary. */
public final class DashDOMReaderTest {
    private static final Path JAVA = Path.of(System.getProperty("java.home"), "bin",
            System.getProperty("os.name").startsWith("Windows") ? "java.exe" : "java");
    private static final String ORIGIN = "https://docs.example.org";
    private static final Duration TIMEOUT = Duration.ofSeconds(15);

    @FunctionalInterface
    private interface Operation {
        void run() throws Exception;
    }

    private static void check(boolean result, String reason) {
        if (!result) {
            throw new AssertionError(reason);
        }
    }

    private static <T extends Exception> T expect(Class<T> type, Operation operation) throws Exception {
        try {
            operation.run();
        } catch (Exception error) {
            if (type.isInstance(error)) {
                return type.cast(error);
            }
            throw error;
        }
        throw new AssertionError("Expected " + type.getName());
    }

    private static void policy() throws Exception {
        var reader = new DashDOMReader(JAVA, ORIGIN + "/", TIMEOUT);
        var args = reader.command("https://DOCS.example.org:443/新", 12, 80);
        check(args.equals(List.of(JAVA.toString(), "--https-only", "--allow-origin", ORIGIN + "/",
                "navigate", "https://DOCS.example.org:443/%E6%96%B0",
                "--no-js", "--text", "--offset", "12", "--limit", "80")), "Unexpected native arguments");
        for (String invalid : List.of("http://docs.example.org", "https://docs.example.org:0",
                "https://docs.example.org:65536", "https://docs.example.org:", ORIGIN + "/path",
                ORIGIN + "?", "https://user@docs.example.org", "https://*.example.org", "docs.example.org")) {
            expect(IllegalArgumentException.class, () -> new DashDOMReader(JAVA, invalid, TIMEOUT));
        }
        for (String invalid : List.of("http://docs.example.org/", ORIGIN + ":444/", ORIGIN + ".other/",
                "https://user@docs.example.org/", ORIGIN + "/?private", ORIGIN + "/#private",
                ORIGIN + "/bad path", ORIGIN + "/bad%xx", ORIGIN + "/" + "a".repeat(8192), "--help")) {
            expect(IllegalArgumentException.class, () -> reader.command(invalid, 0, 100));
        }
        expect(IllegalArgumentException.class, () -> reader.command(ORIGIN, -1, 1));
        expect(IllegalArgumentException.class, () -> reader.command(ORIGIN, 0, 0));
        expect(IllegalArgumentException.class, () -> reader.command(ORIGIN, 0, 4001));
        expect(IllegalArgumentException.class, () -> new DashDOMReader(Path.of("dashdom"), ORIGIN, TIMEOUT));
        expect(IllegalArgumentException.class, () -> new DashDOMReader(JAVA, ORIGIN, Duration.ZERO));
        expect(IllegalArgumentException.class, () -> new DashDOMReader(JAVA, ORIGIN, Duration.ofSeconds(121)));
    }

    private static String sample() {
        return "{\"text\":\"東京 " + "x".repeat(100_000) + "\"}";
    }

    private static void worker(String mode) throws Exception {
        // Requiring EOF verifies that the client closes child stdin.
        if (System.in.read() != -1) {
            System.exit(3);
        }
        switch (mode) {
            case "ok" -> {
                System.err.write(new byte[300_000]);
                System.out.write((sample() + "\n").getBytes(StandardCharsets.UTF_8));
            }
            case "failure" -> {
                System.out.println("{\"text\":\"private\"}");
                System.err.println("private diagnostic");
                System.exit(7);
            }
            case "oversize" -> System.out.write(new byte[256 * 1024 + 1]);
            case "invalid" -> System.out.write(new byte[] {'{', (byte) 0xff, '}'});
            case "truncated" -> System.out.print("{");
            case "stall" -> Thread.sleep(30_000);
            case "lateExit" -> {
                System.out.println("{}");
                System.out.close();
                Thread.sleep(30_000);
            }
            default -> throw new AssertionError(mode);
        }
    }

    private static String collect(String mode, Duration timeout, boolean interrupt) throws Exception {
        Process child = new ProcessBuilder(JAVA.toString(), "-cp", System.getProperty("java.class.path"),
                DashDOMReaderTest.class.getName(), "--worker", mode)
                .redirectError(ProcessBuilder.Redirect.DISCARD).start();
        try {
            if (interrupt) {
                Thread.currentThread().interrupt();
            }
            return DashDOMReader.collect(child, System.nanoTime() + timeout.toNanos());
        } finally {
            if (child.isAlive()) {
                child.destroyForcibly().waitFor(3, TimeUnit.SECONDS);
                throw new AssertionError("Reader left a live child after " + mode);
            }
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 2 && args[0].equals("--worker")) {
            worker(args[1]);
            return;
        }
        policy();
        check(collect("ok", TIMEOUT, false).equals(sample()), "Lost or truncated UTF-8 output");
        var error = expect(DashDOMReader.ExitException.class, () -> collect("failure", TIMEOUT, false));
        check(error.status() == 7 && !error.getMessage().contains("private"), "Leaked failed worker output");
        for (String mode : List.of("oversize", "invalid", "truncated")) {
            expect(IOException.class, () -> collect(mode, TIMEOUT, false));
        }
        for (String mode : List.of("stall", "lateExit")) {
            expect(TimeoutException.class, () -> collect(mode, Duration.ofMillis(500), false));
        }
        expect(InterruptedException.class, () -> collect("stall", TIMEOUT, true));
        System.out.println("Java reader policy, stdout, exit, deadline, interruption and cleanup checks passed");

        if (args.length == 1) {
            // DashDOM rejects this literal while validating its origin allowlist, before DNS or HTTP.
            String local = "https://127.0.0.1";
            var nativeReader = new DashDOMReader(Path.of(args[0]).toAbsolutePath(), local, TIMEOUT);
            var denied = expect(DashDOMReader.ExitException.class, () -> nativeReader.read(local + "/"));
            check(denied.status() == 1, "Expected native network policy rejection");
            System.out.println("Native DashDOM private-origin rejection passed");
        }
    }
}
