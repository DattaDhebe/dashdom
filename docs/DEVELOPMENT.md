# DashDOM source build

These checks exercise the current branch. Build a local executable first.
On Windows use `target/release/dashdom.exe`. Existing v0.6.0 packages
do not contain these changes.

```sh
cargo build --locked --release
cargo test --locked --all-targets
cargo test --locked --doc
cargo clippy --locked --all-targets --all-features -- -D warnings
```

## Choose the right read

| Task | Entry point | What to check |
| --- | --- | --- |
| Read a JavaScript app | `navigate URL --idle-ms 150 --overview` | A quiet interval is a heuristic. Add `--wait-for SELECTOR` for a known result. |
| Read an article or product page | `navigate URL --markdown` | Use `--overview` for data, revision and continuation fields. |
| Discover related documents | `crawl URL --max-pages 10 --concurrency 2 --delay-ms 500` | Add `--javascript --overview` for dynamic links and data. [Save and resume a queue](CRAWLING.md). |
| Diagnose a failed read | `--json-errors navigate URL` | Use the code and stage on stderr to decide what to do next. |
| Keep several tabs open | `dashdom mcp` | Send a different `session_id` for each isolated tab. |

See [readiness](SPEC.md#page-readiness-and-diagnostics-source-build),
[crawling](SPEC.md#static-crawling-source-build) and
[views](SPEC.md#choose-how-much-to-return) for exact behavior and limits.
Use the [Rust library](../src/lib.rs) directly or connect through these clients.

- The [Python and Node.js clients](../integrations/clients/) can exchange
  named tab profiles. Opening a profile explicitly loads each saved URL.
  Paths and tab names are plaintext. The clients leave out query strings,
  fragments, cookies, form entries and browser storage. This reopens pages
  without restoring a login or replaying submissions. For preferences
  that survive a restart, use an [origin-bound profile](PROFILES.md).
- The [HTTP bridge](../integrations/local-api/) accepts authenticated
  reads on loopback. Each read starts a fresh process.
- The [CDP bridge](../integrations/cdp/) offers a small read-only subset
  over a local WebSocket. It cannot execute arbitrary client scripts.
  The separate [Playwright bridge](../integrations/cdp/PLAYWRIGHT.md)
  runs one worker per page. A stock Playwright client can locate by CSS,
  text, label, role or test ID, filter matches and act on form controls.
  The bridge supports selected assertions. It cannot determine occlusion
  or reproduce layout-dependent actions.
- The [isolated MCP server](../integrations/isolation/) runs each named
  tab in a separate worker. Optional Linux containers start offline.
  Read the [deployment boundaries](../SECURITY.md) before enabling networking.
- [Linux resource limits](../integrations/limits/) bound reads and crawls.
  [MCP Inspector](../integrations/hosts/) exercises a separate client.

## Reproduce compatibility checks

The following tests run on controlled local pages with Python 3.11+.
The client test also uses Node.js 20+. They require no account or model.

```sh
python -B benchmarks/compat/test_compat.py
python -B benchmarks/compat/run.py --dashdom target/release/dashdom
python -B scripts/compare_routes.py --dashdom target/release/dashdom
python -B scripts/check_frameworks.py target/release/dashdom --dom-only
python -B integrations/clients/test_clients.py target/release/dashdom
python -B integrations/clients/test_storage.py target/release/dashdom
python -B integrations/local-api/test_server.py
python -B scripts/check_policy.py target/release/dashdom -v
python -B integrations/isolation/test_isolation.py --dashdom target/release/dashdom -v
python -B benchmarks/compat/score.py docs/results/site-audit/paired.json
```

To exercise native locator calls, install the pinned Playwright client
and WebSocket dependency in a virtual environment. A Chrome installation
is unnecessary for these tests.

```sh
python -m pip install -r integrations/cdp/requirements.txt playwright==1.66.1
python -B integrations/cdp/test_playwright.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_locators.py --dashdom target/release/dashdom -v
```

The [public compatibility runner](../benchmarks/compat/) has 100 candidate
HTTPS pages. Live collection is opt-in. It fetches permitted pages once
and replays static HTML locally without JavaScript. The report separates
source availability, selector matches, content differences and engine
errors. Report the number of eligible pages with any success rate.
Static replay alone cannot establish JavaScript compatibility.
The [Windows test record](results/compat-windows/) separates the initial
static replay from the follow-up local checks and the release build measurements.
All [987 URL constructor checks](results/compat-windows/urls-current.json)
passed without skips. The [paired audit](results/site-audit/) preserves
both sets of public checks and the 15 local fixtures. Of the 100 public
candidates, 62 passed the original checks and 72 passed revised ones.
All four browsers agreed. The broader 90% goal remains open.

## Framework fixtures

For React and Vue, download the official archives into an ignored folder.
The checker verifies pinned hashes and reads only the requested bundles.

```sh
mkdir -p target/framework-lab
npm pack --ignore-scripts --pack-destination target/framework-lab react@18.3.1 react-dom@18.3.1 vue@3.5.13
python -B scripts/check_frameworks.py target/release/dashdom target/framework-lab
python -B scripts/check_spa_builds.py target/release/dashdom --build
```

The [React and Vue check](../scripts/check_frameworks.py) tests mount,
two button clicks, stable element identity across list updates, two Back
steps and Forward. The [compiled Angular and Next.js checks](../tests/spa/)
test a client-side update and history change. All four apps check event
order, a failed dynamic import and successful recovery. They return
a failure when an app fails to mount or navigate. The [Preact fixture](../scripts/check_preact.py)
also covers lazy imports. Each is a small app, with no graphical rendering.

## Measure the engine

For a paired Lightpanda comparison, use the [dedicated Linux runbook](DEDICATED_LINUX.md).
The `plan` command and mocked preflight tests work without dedicated hardware.
Only a run on a reserved physical host can produce a dedicated result.

```sh
python -B benchmarks/compat/engine_health.py --dashdom target/release/dashdom --build release
```

Use a release build and record the executable hash, OS and architecture.
Five fresh MCP processes measure startup through tool discovery and
resident memory 200 ms after discovery with no page open. The first sample
can differ substantially from later starts. Keep all samples. The proposed
targets are median startup below 20 ms, median idle memory below 20 MB
and a binary below 15 MB, using decimal MB. `--enforce` returns an error
on a missed target. A missing measurement is reported separately.
On Linux and macOS, run `python -B benchmarks/compat/child_usage.py target/release/dashdom`
in a fresh process for one child’s CPU time and peak resident memory.

Longer-term targets are at least 90% success on representative websites
and 95% on agent workflows. Count a workflow only if its final answer,
state and request count are correct. Report skipped cases, first-attempt
failures and the workload version. Do not infer either target from a few
framework demos or treat unlike timing boundaries as speedups.

## Release criteria

1. Require a successful native build and package check on every distributed
   platform. Test the packaged binary, the 20 automation tasks and the 48
   multilingual variants with no retry. Keep the frozen MCP replay unchanged.
2. Run the framework, profile and client tests. Review any new mismatch
   in the [URL constructor corpus](../benchmarks/compat/#url-constructor-tests).
   CI compares individual case IDs and fails on new DashDOM errors.
3. Report the five process samples per platform. Investigate any missed
   performance target on a dedicated machine before making a speed claim.
4. For a broad compatibility claim, freeze representative pages and agent
   workflows before testing. Separate unreachable sources from incorrect
   answers and record all attempts. The static replay, scripted examples
   and local automation suite answer different questions.
