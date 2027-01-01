# DashDOM source build

Build the engine from the repository root. On Windows use
`target/release/dashdom.exe`. Keep the Python integrations and executable
on the same version. The [architecture guide](ARCHITECTURE.md) describes
which process owns each document and how commands reach the engine.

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
| Edit a field step by step | `dashdom_interact` over MCP | Focus a text field, select or type text, then check the new revision and state. |

See [readiness](SPEC.md#page-readiness-and-diagnostics-source-build),
[crawling](SPEC.md#static-crawling-source-build) and
[views](SPEC.md#choose-how-much-to-return) for exact behavior and limits.
Use the [Rust library](../src/lib.rs) directly or connect through these clients.

The full server exposes [22 MCP tools](SPEC.md#mcp-contract).
For repeated static reads, opt in to
[conditional GETs](SPEC.md#conditional-static-navigation-source-build)
in a single tab. Configure [DNS rechecks](SPEC.md#dns-rechecks-source-build)
when starting a long-lived server.
The [workflow](SPEC.md#one-call-workflows)
combines a load, optional actions and extraction. Use the
[completion log](SPEC.md#network-completions) to inspect recent subrequests.
Use `tools/list` to check a connected server. Use `dashdom_fill` to set a
field in one call. Choose [`dashdom_interact`](SPEC.md#focus-and-text-editing)
for focus, blur, selection, text insertion, per-character events and deletion.
Use `dashdom_press` for navigation keys or form submission. Handlers can
cancel an edit, move focus or submit a request.

- The [Python and Node.js clients](../integrations/clients/) can exchange
  named tab profiles. Opening a profile explicitly loads each saved URL.
  Paths and tab names are plaintext. The clients leave out query strings,
  fragments, cookies, form entries and browser storage. This reopens pages
  without restoring a login or replaying submissions. For preferences
  that survive a restart, use an [origin-bound profile](PROFILES.md).
- The Python [read pool](../integrations/clients/READ_POOL.md) schedules
  independent reads with a per-origin limit. The
  [crawl scheduler](../integrations/clients/CRAWL_POOL.md) limits parallel
  static crawls by domain and keeps separate checkpoints per site.
- The [HTTP bridge](../integrations/local-api/) accepts authenticated
  reads on loopback. Each read starts a fresh process.
- The [CDP bridge](../integrations/cdp/) offers a small read-only subset
  over a local WebSocket. It cannot execute arbitrary client scripts.
  The separate [Playwright bridge](../integrations/cdp/PLAYWRIGHT.md)
  runs one worker per page. A stock Playwright client can use CSS, roles,
  text, labels, test IDs and bounded [XPath and regular expressions](../integrations/cdp/SELECTORS.md).
  The bridge supports editing, selected assertions and accessibility
  snapshots with revision-bound references. It supports bounded
  [same-origin child frames and popups](../integrations/cdp/PLAYWRIGHT.md#frames-and-popups).
  Child frames have independent cookies, storage and scripts. The bridge
  cannot run arbitrary client JavaScript, capture screenshots or perform
  layout-dependent interactions.
- The [isolated MCP server](../integrations/isolation/) runs each named
  tab in a separate worker. The standard `dashdom mcp` command keeps
  sessions in one process. Separate native workers use the launcher's
  privileges by default. Both the isolated MCP and Playwright servers
  offer an optional Linux sandbox, Windows Job Objects or offline-by-default containers.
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
python -B integrations/clients/test_read_pool.py --dashdom target/release/dashdom
python -B integrations/clients/test_crawl_pool.py --dashdom target/release/dashdom
python -B benchmarks/compat/test_button_observation.py --dashdom target/release/dashdom
python -B integrations/local-api/test_server.py
python -B scripts/check_policy.py target/release/dashdom -v
python -B integrations/isolation/test_isolation.py --dashdom target/release/dashdom -v
python -B benchmarks/compat/project_pages.py --current --dashdom target/release/dashdom
python -B benchmarks/compat/score.py docs/results/site-audit/paired.json
```

On Windows, verify the [Job Object policy](../integrations/isolation/#native-windows-jobs)
using the native executable. The tests exercise process limits, startup
failure and cleanup after the broker closes.

```powershell
python -B integrations/isolation/test_isolation.py --dashdom target/release/dashdom.exe --windows-job -v
```

To exercise native locator calls, install the pinned Playwright client
and WebSocket dependency in a virtual environment. A Chrome installation
is unnecessary for these tests.

```sh
python -m pip install -r integrations/cdp/requirements.txt playwright==1.66.1
python -B integrations/cdp/test_bridge.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_playwright.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_locators.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_actions.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_selectors.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_frames.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_popups.py --dashdom target/release/dashdom -v
```

The tests drive local pages through the unmodified client. Check the event
order, canceled edits, Unicode caret movement and stale reference errors
as well as the final field value. The first command after installation
tests the separate read-only endpoint.

### Verify Linux worker restrictions

On an x86-64 Linux host with Landlock ABI 4+, `libseccomp.so.2` and
64-bit Python 3.11+, run the [native sandbox check](../integrations/isolation/README.md#native-linux-sandbox)
as an unprivileged user. The launcher targets Ubuntu 24.04 library paths.

```sh
python -B integrations/isolation/test_isolation.py --dashdom target/release/dashdom --linux-sandbox -v
python -B integrations/limits/test_limits.py --dashdom target/release/dashdom -v
```

The first check exercises restricted workers, denied operations and
independent sessions. The second tests resource limits for CLI reads and
crawls. To run the Playwright bridge with the native restrictions, add
`--linux-sandbox` to its `--dashdom` command. If the required restrictions
cannot be installed, startup fails. The native sandbox shares host
namespaces and preserves the browser's outbound network policy. It does
not provide full browser sandbox parity. Run the [container checks](../integrations/isolation/README.md#check-isolation)
separately when using `--image`.

### Interpret website results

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

For React, Vue and Lit, download the official archives into an ignored folder.
The checker verifies pinned hashes and reads only the requested bundles.

```sh
mkdir -p target/framework-lab
npm pack --ignore-scripts --pack-destination target/framework-lab react@18.3.1 react-dom@18.3.1 vue@3.5.13 lit-html@3.3.3
python -B scripts/check_frameworks.py target/release/dashdom target/framework-lab
python -B scripts/check_spa_builds.py target/release/dashdom --build
python -B scripts/check_angular_http.py target/release/dashdom
python -B scripts/check_lit.py target/release/dashdom target/framework-lab
python -B scripts/check_blob_reads.py target/release/dashdom
python -B scripts/check_date_reads.py target/release/dashdom
python -B scripts/check_frame_reads.py target/release/dashdom
python -B scripts/check_media_fallback.py target/release/dashdom
python -B scripts/check_selection_reads.py target/release/dashdom
python -B scripts/check_range_edits.py target/release/dashdom
python -B scripts/check_locale_matrix.py target/release/dashdom
```

The [React and Vue check](../scripts/check_frameworks.py) tests mount,
two button clicks, stable element identity across list updates, two Back
steps and Forward. The [compiled Angular and Next.js checks](../tests/spa/)
test a client-side update and history change. All four apps check event
order, a failed dynamic import and successful recovery. They return
a failure when an app fails to mount or navigate. The [Preact fixture](../scripts/check_preact.py)
also covers lazy imports. Each is a small app, with no graphical rendering.

The [selection checks](../scripts/check_selection_reads.py) cover a
partial selection across a timetable update and the actual installation
and agent setup pages. The harness supplies a clipboard that always
rejects writes, then verifies the selection and page feedback. It never
executes the commands. See the [DOM range tests](../tests/mcp_stdio/selection.rs)
for the edit, document isolation and notification cases.
The [edit matrix](../scripts/check_range_edits.py) checks both endpoints
and the collapsed flag at 16 positions after each of 35 edits. Its
expected results come from Chrome, Edge, Firefox and WebKit.

The [media fallback checks](../scripts/check_media_fallback.py) compare
the text of an announcement with two scripted alternatives. One tests
an unsupported audio type. The other handles a rejected video playback
promise. The fixtures contain no playable media. The
[request log test](../tests/mcp_stdio/media_policy.rs) also checks that
a click fetches only the transcript.

The [inline frame checks](../scripts/check_frame_reads.py) load each
fixture twice on loopback. The first read must see a placeholder with
scripts disabled. A second read must return the correct data, including
the change after a click in the preview. Each task fails on an unexpected
request. Use the browser comparison flags below to run the same fixtures
in Chrome, Edge, Firefox and WebKit.

The [date checks](../scripts/check_date_reads.py) test a UTC control,
a daylight saving transition, Tokyo dates and a click that changes the
displayed zone. Use the same browser flags as the binary checks below.
The [locale matrix](../scripts/check_locale_matrix.py) uses full-ICU
Node.js to compare strings and parts from real page scripts. The
reference uses Node 24.22.3, ICU 78.3 and CLDR 48.0. Run
`node scripts/generate_date_patterns.mjs --check` with that version
to verify the checked-in patterns. Omit `--check` to regenerate.
Keep the [CLDR license](../src/script/CLDR-LICENSE.txt) with the data.
Normal builds and the installed browser require no Node.js runtime.

The [binary read checks](results/blob-reads/) use a local server and
require no npm packages. They compare the same timetable in text and
binary form and verify a ticket preview after a click. Add
`--chrome PATH --all-browsers` to include Chrome, Edge, Playwright
Firefox and WebKit. Use `--output PATH` for a new report.

The [Angular HTTP and Lit checks](results/framework-clients/) run
separately. The Angular check reuses the installed SPA compiler to
compare plain fetch and both `HttpClient` backends. The Lit check
loads the production ES module and verifies a button update in place.
Both accept `--chrome PATH` for a local reference run and `--output PATH`
for a new JSON report. Run `python -B scripts/render_framework_clients.py --check`
to verify the README against the recorded comparisons.

## Measure the engine

The [latest v1.5 study](results/engine-991a76e/) includes the reviewed
button changes. It uses the same engine source as the release candidate
on the Windows GNU toolchain. The release uses MSVC on Windows.

The [earlier v1.5 study](results/engine-5c0e7ed/) used an optimized
Windows GNU executable built from `5c0e7ed`. It predates the
[reviewed button](CRAWLING.md#one-reviewed-button-source-build) and
changes to the shared page script runtime. Keep those measurements
attributed to that source when comparing a new build.

The [100-session trial](results/engine-5c0e7ed/#concurrent-sessions-and-connections)
used four persistent workers. A separate [24-hour attempt](results/engine-5c0e7ed/#endurance)
failed during round 413. Follow the [endurance guide](../benchmarks/compat/SOAK.md)
to verify an independent run against its executable and memory budget.
The [300-workflow study](../benchmarks/compat/ROSTER.md) measures different
tasks and requires its own reviewed workload and first-attempt results.

For the new single-call extraction path, run
`python -B scripts/check_workflow_replies.py target/debug/dashdom`.
This loopback check uses the four frozen extraction cases, both seeds
and 40 scored blocks per seed. It verifies each result and request
sequence, then counts all MCP reply bytes and calls after warm-up.
Both workers use the same binary. Byte totals include JSON-RPC framing
and can vary with port and request ID lengths. They measure transport
volume only.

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

## Check CLI and MCP compatibility

The [v1 stability policy](STABILITY.md) identifies the public interfaces.
These checks use local fixtures and a frozen baseline. Run them against
the candidate executable before tagging a release.

```sh
python -B scripts/test_v1_contract.py -q
python -B scripts/check_v1_contract.py target/release/dashdom
python -B benchmarks/compat/js_snapshots.py --project --dashdom target/release/dashdom
```

The JavaScript check first verifies that the expected result is absent
with scripts disabled, then requires it with scripts enabled. The local
project pages do not count toward the public website target.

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

## Source inventory and signed provenance

The v1.9 development branch builds a CycloneDX 1.5 inventory from
`Cargo.toml` and `Cargo.lock`. It includes every locked crates.io package,
registry checksum and dependency edge across targets and features. The
source hashes normalize line endings to LF. This inventory excludes
toolchains, system libraries, separately bundled code and other ecosystems.
It cannot establish which packages the linker retained.

```sh
python -B scripts/source_sbom.py --output source.cdx.json
python -B scripts/source_sbom.py --check source.cdx.json
python -B scripts/test_source_sbom.py
python -B scripts/test_check_release.py
```

For release tags from v1.9.0, the [primary build workflow](../.github/workflows/ci.yml)
checks the manifest and requests signed provenance for its 15 files before
publication. This includes the five native archives and their checksums,
the aggregate checksum file, MCP bundle, server metadata, npm archive and
source inventory. The primary signing job runs only for a release tag in
the public repository. It checks each file against the returned bundle,
repository, workflow, tag and source revision before publication.
The [installer](../.github/workflows/installers.yml) and
[container](../.github/workflows/container.yml) workflows use a separate
commit on `main` after the native downloads have been verified. For releases
with a published `provenance.json`, those jobs also sign and verify their
downloadable files. The exported image archives and the OCI registry
references are distinct artifacts.

For an attested release, set `TAG` to the expected tag, `COMMIT` to its
independently verified full commit ID and `ASSET` to the local path of each
primary download. Use [GitHub CLI verification](https://cli.github.com/manual/gh_attestation_verify)
before launching a program from it.

```sh
gh attestation verify "$ASSET" --repo DattaDhebe/dashdom \
  --signer-workflow DattaDhebe/dashdom/.github/workflows/ci.yml \
  --source-ref "refs/tags/$TAG" --source-digest "$COMMIT" \
  --deny-self-hosted-runners
```

The [offline release check](../scripts/check_release.py) regenerates
the inventory from the tagged Cargo files. It checks local bytes and
published checksums separately from signature verification. Verify that
both checks pass. Provenance identifies the build workflow and source.
It gives no independent assessment of the software or its isolation.

### Check the published downloads

Use a trusted checkout containing the release reports. Set `TAG` to the
release you intend to check, for example `v1.9.0`. Use a new download directory.
The [verifier](../scripts/verify_published.py) requires Python 3.11+ and
an authenticated GitHub CLI with attestation support.

```sh
gh release download "$TAG" --repo DattaDhebe/dashdom --dir "downloads/$TAG"
python -B scripts/verify_published.py "docs/results/$TAG" "downloads/$TAG"
```

The [read-only check](../.github/workflows/provenance.yml) runs after
the release reports land on main. It checks the files against the hashes
in `packages.json` and the signing revisions in `provenance.json`.
For secondary files use `--source-ref refs/heads/main` with the recorded
installer or container commit and the matching workflow. The current
branch tip can change after publication.

Each signing run retains its verified bundle for seven days in Actions.
Find `provenance-WORKFLOW-RUN_ID-RUN_ATTEMPT` in the run that published
the files. Replace `WORKFLOW` with `ci`, `installers` or `container`.
Extract the corresponding `.jsonl` file for use with `--bundle`.
The online check uses GitHub's attestation service.

## Compare native builds

Run [the comparator](../scripts/compare_rebuilds.py) with the six candidate
and six tag measurements for one source revision. It rejects a reused
workflow run, duplicate jobs and platform changes. Add `--require-all`
to require identical SHA-256 digests on every platform.

The [v1.5.0](results/rebuilds/v1.5.0/), [v1.6.0](results/rebuilds/v1.6.0/),
[v1.7.0](results/rebuilds/v1.7.0/) and [v1.8.0](results/rebuilds/v1.8.0/)
pairs matched on Linux and macOS.
Both Windows binaries differed in each pair. Run
`python -B scripts/test_compare_rebuilds.py` to check every published
comparison from both sets of measurements.

The v1.9 workflow passes `/Brepro` to the
MSVC linker and [repeats the link](../scripts/check_windows_relink.ps1)
after changing only the input modification time. CI checks that the output
was rebuilt and compares both digests. This exercises one job with a warm
dependency cache. Compare results from separate jobs before making wider
claims about reproducibility.

The [v1.9.0](results/rebuilds/v1.9.0/) and
[v2.0.0](results/rebuilds/v2.0.0/) comparisons matched on all six
platforms. Each pair used separate candidate and release runs of the same commit.
These are hashes of the native executables. Archive metadata, installer
packages and independently provisioned toolchains are outside this check.

On [development revision 511c332](https://github.com/DattaDhebe/dashdom/commit/511c3324d253c51492219cb3717dcd24f4dc31b4),
both Windows jobs produced the same bytes on the second link. Each
digest also matches the executable used for that job's startup test.
The ARM64 executable is tested in CI only.

| Job | SHA-256 before and after relinking |
| --- | --- |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52719266254/job/163160623891) | `6d3460d4780f9a2bff1e601abf28d0dc655f358b16d7cee99d8bbb1a5a6eadab` |
| [Windows ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52719266254/job/163160623151) | `5d20dd203451b91183a63e5fd282270f4e9817118b7ed4550fc01f0ccb1e01bd` |

## Publishing each version

1. Put one release version, its changelog, limitations and source changes
   in a tested commit. Record its full Git ID. Keep the next version's
   work on a separate branch until distribution verification is complete.
2. After the checks above, tag that exact commit with the matching
   `vMAJOR.MINOR.PATCH` and publish the tag. Verify the release job, the
   native archives, the npm release archive and the MCP Registry record.
   Use a new patch version for a correction to published code.
3. Pin verified hashes in the installer and container builds. When updating
   `server.json`, update the corresponding setup examples in `docs/agents.html`
   and `docs/install.html` in the same commit. Run
   `python -B benchmarks/compat/project_pages.py --current --dashdom PATH`
   against the downloaded executable before pushing. Keep previous wheel
   versions available and add new download links as their assets become
   available.
4. Check the installer, container and public installation jobs. Upgrade
   from the previous stable release in clean npm and Python environments.
   Keep all native measurements, including missed targets. Follow the
   [offline verification example](results/v1.4.0/#verify-a-local-copy)
   with the new version and save its checksums and executable hashes.
5. Publish the verified download index, README and benchmark reports.
   Compare the public pages with the committed files before updating
   external references. Use the exact measured source in benchmark links.
