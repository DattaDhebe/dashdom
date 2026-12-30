# DashDOM DevTools

Record one tab, inspect a slow call or failed request, and compare document
samples in a standalone HTML dashboard. The v1.8 development tools run from
this source checkout with Python 3.11+ and the standard library.

## Try the local demo

Run these commands from the repository root. For capture, use a trusted
native executable from the same checkout. Replace `target/release/dashdom`
with its actual path, including `.exe` on Windows. Choose unused output
names in an existing private directory. The tools refuse to overwrite files.

```sh
python -B integrations/devtools/dashdom_devtools.py doctor --binary target/release/dashdom
python -B integrations/devtools/dashdom_devtools.py trace --binary target/release/dashdom --demo --output demo.json
python -B integrations/devtools/dashdom_devtools.py inspect demo.json
python -B integrations/devtools/dashdom_devtools.py dashboard demo.json --output demo.html
```

Open `demo.html` in a browser with JavaScript enabled. The dashboard embeds
the validated trace and runs offline. You can close DashDOM before opening
it. The `inspect`, `dashboard` and `otel` commands need only the source files
and the saved trace. They never replay actions or visit the recorded page.

To follow the page while it runs, add `--follow 5` to `trace`. This
streams one JSON line per completed request, new console entry and
sample to standard error. Standard output still contains the final summary.
Choose 1 to 30 seconds. After navigation or the demo click, DashDOM takes
up to four additional samples per second before its final wait. The time
limit controls sampling only. Calls in progress have their own deadlines.
Frequent sampling can affect timings. The trace file retains the tree
outline and tool calls. The live stream omits both.

The demo starts a temporary loopback site, navigates, clicks **Check** and
waits for two Fetch requests to finish. Look for three calls, two requests
and two samples. A browser with console support also reports two entries.
Save the exact `origin_ns` integer printed by `trace` if you plan to export
OpenTelemetry data. The saved trace and dashboard omit this timestamp.

## Read the dashboard

| View | What to check |
| --- | --- |
| **Operations** | Compare tool durations and inspect the stage and code of each failed call. Bars use the recorder clock. |
| **Network** | Pick a document. Rows follow request completion order. Bars show start and duration on that document's own clock. |
| **Document** | Compare control counts, changes, removals and text or title change flags. Select a snapshot under **Light DOM** to expand its branches when available. |
| **Console** | Pick a document to see levels and argument counts. Times indicate when the recorder observed the entries. |

**Failures only** filters calls that raised errors, requests that were
cancelled, lack a status or returned HTTP 400 or above, and console entries
at error level. The `inspect` summary counts only failed **calls** in
`failures`. A dash indicates unavailable data. The first sample of a
document has no comparison. A stale snapshot or a page change during
sampling can also prevent comparison.

Times appear in milliseconds. Document and revision numbers are local
ordinals. Network timing restarts for each document, so avoid aligning those
bars with operation times. CPU is cumulative and RSS is current resident
memory across the local browser process, including other tabs. These
measurements are best effort on Linux and Windows.

## Capture an authorized page

Replace the example with a public HTTPS page you have permission to visit.
**This command makes real requests and runs page scripts.** Scripts can
initiate further requests. Keep credentials and sensitive query values out
of the command line.

```sh
python -B integrations/devtools/dashdom_devtools.py trace --binary target/release/dashdom --url https://example.org/ --output page.json
```

The CLI starts a fresh browser, restricts requests to the supplied HTTPS
origin and leaves private network access off. Cross-origin redirects and
dependencies can fail. It samples after navigation, waits for 250 ms of
idle time with a 5-second wait timeout, then samples again. It does not
click controls on this page. If a DashDOM operation fails during capture,
the command can save a partial trace, set `failed` to `true` in its summary
and exit with status 1. Inspect the file before repeating a live operation.

`doctor` starts the local MCP client without navigating. Its `ready` flag
checks the tools and arguments for demo and URL capture, including
`overview` responses and `idle_ms` waits. The `timing`, `console` and `structure` flags
report optional capabilities separately. Older builds may omit timings,
console entries or the tree. A zero redirect count can also mean the
browser lacks redirect reporting.

## Compare past builds and releases

Choose a browser and a metric in [Benchmark history](https://dattadhebe.github.io/dashdom/history.html).
Select **Release startup** for a single runner across releases.
To generate a standalone copy from the current source tree, run

```sh
python -B integrations/devtools/dashdom_devtools.py benchmark --output history.html
```

The command verifies the stored results and embeds them in a new page.
It needs no live browser. Each ratio compares two medians from the same
Windows study. Hosted startup includes launching the process and listing
MCP tools. See the [methods](../../docs/BENCHMARKS.md) and the separate
[compatibility report](../../docs/compat-summary.md).

## Record your own Python workflow

Pass an already navigated [Python SDK tab](../clients/README.md#browser-sessions)
to this function from the repository root.

```python
from integrations.devtools.recorder import Recorder
from integrations.devtools.otel import export_trace

def inspect_read(tab):
    recorder = Recorder(tab, max_events=256, sample_process=False, structure=True)
    recorder.observe()
    recorder.call("dashdom_text", limit=1000)
    recorder.observe()
    return recorder.dumps(), export_trace(recorder.trace(), recorder.origin_ns)
```

`call` forwards one tool call and returns its original result or propagates
its exception. Use the recorder for each operation you want timed. Direct
tab calls bypass it. `observe()` explicitly probes history, snapshots,
available changes and activity. These probes do not appear as operations.
There is no background polling or automatic retry. Keep `structure=False`
(the SDK default) to omit the tree. The CLI requests it when advertised.

## Export OpenTelemetry JSON

Replace `START_NS` with the decimal `origin_ns` from the **same capture**.
Keep all digits intact. The relative trace cannot recover the original
Unix timestamp if you lose it.

```sh
python -B integrations/devtools/dashdom_devtools.py otel demo.json --origin-ns START_NS --output demo.otlp.json
```

This writes an OTLP JSON `ExportTraceServiceRequest` locally. Each retained
call becomes an independent root client span with a fresh trace ID and span
ID. The exporter preserves measured durations and attaches the diagnostic
code and stage to failures. Requests, samples and console entries are
excluded. No collector, provider or upload is involved.

## Coverage and privacy

- The recorder keeps at most 1,024 events and 512 KiB of compact trace JSON.
  It discards the oldest rows first. Check `dropped` and dashboard warnings
  for missing events. Browser request history and console buffers can also
  lose entries between samples. Network rows cover recorded script activity,
  so the table is an incomplete record of page traffic.
- A tree contains up to 128 light DOM elements across 32 levels. The native
  scan also stops after 4,096 child nodes. It keeps only parent indexes and
  fixed tag names. Unlisted tags appear as `other`. The scan skips shadow
  trees and the contents of scripts, styles, templates, noscript elements,
  inputs, textareas, selects and iframes.
  **Partial tree** marks a scan limit.
- The saved trace omits URLs, page text, attributes, form values, tool
  arguments and replies, exception messages and console values. The
  underlying browser and your application still handle page data. Timing,
  structural patterns, status codes and process measurements can reveal
  activity. Treat JSON, HTML, terminal output and OTLP files as private.
  Validation checks the schema and limits. It cannot establish who made a
  trace. Generate a fresh dashboard locally from JSON you intend to inspect.

## Run the checks

```sh
python -B integrations/devtools/test_recorder.py
python -B integrations/devtools/test_otel.py
python -B integrations/devtools/test_viewer.py
```

The default checks skip live sessions and browser UI tests. To exercise
loopback capture, pass the native binary as the first argument to
`test_recorder.py` or `test_viewer.py`. Append `--require-timing`,
`--require-console` and `--require-structure` to require those capabilities.
With Python Playwright and a browser already installed, run
`python -B integrations/devtools/test_viewer.py --browser chromium` to check
the generated local file.
