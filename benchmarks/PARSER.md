# Static HTML CLI comparison

The [saved Windows comparison](../docs/results/cli-5c0e7ed/) includes
four paired trials and a command to verify their results offline.

Use [parser_cli.py](compat/parser_cli.py) to compare two native DashDOM builds on
one idle machine. Use the same compiler, target, dependency lock and release
settings for both builds. For a parser comparison, keep other changes out
of the candidate. Save each binary separately and record its source commit.

Run from the repository root with Python 3.11 or newer on Windows, Linux or
macOS. The command uses the standard library and the existing Windows
counter helper. Use native executable paths, including `.exe` on Windows.

```sh
python -B benchmarks/compat/parser_cli.py --baseline target/before/dashdom --candidate target/after/dashdom --pairs 8 --out target/parser-comparison.json
```

The server binds to a random port on `127.0.0.1` and holds both UTF-8
documents in memory before timing. The small fixture is 4,157 bytes and
the large fixture is 4,083,881 bytes. Each fresh CLI process runs
`navigate --no-js --extract "main [data-proof]"` with only that origin
allowed. Each run must issue exactly one GET and return the expected
heading, middle paragraph and footer, including entities and non-ASCII
text. The driver compares output bytes after replacing the loopback origin.
Any mismatch, timeout, failed command or missing counter stops the run.

Pair zero warms both builds on both pages. The measured pairs alternate
which build runs first for each page. Choose an even count from 2 to 30.
The report retains all samples in execution order, binary and fixture
digests, and separate medians by page and build. Pair zero is excluded
from those medians. Each invocation requires a new output file.

- `elapsed_ns` spans CLI startup through exit, including loopback transfer,
  decoding, parsing, DOM indexing, extraction and JSON output.
- `cpu_ns` sums user and kernel CPU time charged to the child process.
  A short command may finish within one clock tick and report zero.
  Compare the timing distributions with elapsed time to identify runs
  affected by scheduling or network waits. These counters have lower
  resolution than their nanosecond storage unit.
- `peak_bytes` measures the child process peak working set on Windows
  or peak resident set on Linux and macOS. A fresh Python helper per
  invocation keeps Unix child counters independent. Its startup time
  and the server's memory are outside the measured command.

Compare like counters on the same operating system. These measurements
cover two synthetic static reads. They cannot establish parser-only speed,
JavaScript performance, warm-session memory or public website compatibility.
