# Classic workers created from Blob URLs

The development build passed **4/4 local pages**, up from 1/4. Chrome,
Edge, Firefox and WebKit passed the same four pages in both trials.

| Windows x64, 1 January 2027 | Plain output | Worker reply | Immediate revocation | Two blocked workers |
| --- | --- | --- | --- | --- |
| [DashDOM 0a3d0ef](https://github.com/DattaDhebe/dashdom/commit/0a3d0ef83e06d9d2ab2e2c4b56c546a903c08783) | Pass | Fail | Fail | Fail |
| [DashDOM 745b171](https://github.com/DattaDhebe/dashdom/commit/745b171434b679c0237eb32bb178a056f9db5179) | Pass | Pass | Pass | Pass |
| Chrome 159.0.8154.112 | Pass | Pass | Pass | Pass |
| Edge 159.0.4402.78 | Pass | Pass | Pass | Pass |
| Firefox 162.0.1 | Pass | Pass | Pass | Pass |
| WebKit 27.2 | Pass | Pass | Pass | Pass |

[Before](before.json) · [After](after.json) · [Worker limits](../../SPEC.md#dedicated-workers)

Both development binaries report the last release version, 2.1.1.
The commit links and executable digests distinguish the builds. These
results do not describe an upgrade to the published v2.1.1 packages.

## What changed

A page can now use a small JavaScript Blob to start a classic worker.
Revoking the URL immediately after construction leaves the queued
worker's copy intact. A rejected object URL schedules an error without
reserving the only live worker slot. Each blocked worker can therefore
notify the page and let it display a fallback.

The [comparison](../../../scripts/check_worker_blobs.py) opens each
loopback page twice. The static read must return `Wait`. The scripted
read must return the exact text for the case. The local server must see
only the two document GETs. The reply case checks the worker's name
and a computation. The last case requires error events from two
distinct workers under `worker-src 'none'`. No worker runs in that case.
The four tasks contribute zero public website observations.

A saved European Space Agency page motivated the last test. In three
paired local replays, the earlier build stopped with a JavaScript error.
With script recovery enabled, the new build finished and counted two
blocked sources and one exception in each replay. The local policy
deliberately blocked Blob workers. This diagnostic remains partial.
The third-party page and its scripts are excluded from this repository.

## Separate checks on 745b171

- [Public MCP reads](mcp.json) passed 32 Markdown and 32 CSS checks on
  the [same eight URLs](../mcp-reads/cases.json), four rounds each.
  Five URLs are DashDOM documentation. The expected bundle was v2.1.1.
- [500 simultaneous scripted tabs](script-500.json) completed 3,000
  tool calls and 1,500 loopback requests across 20 processes. All workers
  exited cleanly. The largest of seven combined working set samples was
  **952.1 MiB** under the 1,024 MiB budget. The fixture exercises tab
  isolation and lifecycle operations. It does not start 500 Blob workers.

## Reproduce

Check both saved runs and the scale report from the repository root.

```sh
python -B scripts/check_worker_blobs.py --verify docs/results/worker-blobs/before.json docs/results/worker-blobs/after.json
python -B benchmarks/compat/scale.py --sha256 b940f614ba61f83f10d3fb60eb867c91668a98ed494da6b6eb1ad4dea18b100d --javascript --sessions 500 --max-rss-mib 1024 --check docs/results/worker-blobs/script-500.json
```

For a new comparison, build each linked revision with
`cargo build --locked --release --bin dashdom`. Keep the binaries separate.
Use the updated checkout, Python 3.11+, Playwright 1.66.1, its Firefox and
WebKit engines, installed Microsoft Edge and a Chrome executable.

```sh
python -B scripts/check_worker_blobs.py --dashdom "$PREVIOUS" --chrome "$CHROME" --output earlier.json
python -B scripts/check_worker_blobs.py --dashdom "$DASHDOM" --chrome "$CHROME" --output updated.json
python -B scripts/check_worker_blobs.py --verify earlier.json updated.json
```

The verifier expects the published pattern of passes and failures.
Use `--dashdom "$DASHDOM"` alone for a native regression check.
