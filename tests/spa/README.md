# Single-page app navigation and event checks

The [compiled application checks](../../scripts/check_spa_builds.py) open a
departure board and click **Take G24**, then **View timetable**. They check
the URL, heading and available controls at every step, including two Back
and two Forward actions.

| Route | Expected heading | Content |
| --- | --- | --- |
| `/` | Choose a train | Take G24 |
| `/?train=G24` | Train G24 | Take G24 and View timetable |
| `/timetable?train=G24` | Departures for G24 | Platform 9 at 10:25 |

The timetable chunk must first load on the second click. Returning to the
page through history must reuse the chunk. The local server verifies a
single document request and one timetable JavaScript request.

- Angular 21.2.25 uses an ahead-of-time compiled standalone component.
  Signals and a `popstate` listener restore the view from native history.
  esbuild splits the timetable data into an ES module loaded by `import()`.
  This fixture does not install Angular Router.
- Next.js 16.5.3 uses the Pages Router, React 19.3.1 and a webpack static
  export. The initial document contains only a loading message. The button
  appears after hydration, then shallow routing updates the query string.
  The second click uses the Pages Router to load another page through
  a dynamically inserted classic script. App Router, server components
  and server-side navigation are outside this fixture.

Next.js calls `window.scrollTo` while restoring a route. DashDOM accepts
window and element scroll methods, including `scrollIntoView`, as no-ops.
Without layout the scroll offsets stay at zero and no scroll event fires.

The [React and Vue exercises](../../scripts/check_frameworks.py) run both a
client mount and hydration over matching HTML. React 18.3.1 uses
`createRoot` and `hydrateRoot`. Vue 3.5.13 uses `createApp` and
`createSSRApp`. A hydration pass requires the original section, heading,
paragraph and buttons to survive mounting. Each app selects G24 and N80,
goes Back twice and Forward once, then selects B51 to branch history.
Back and Forward must now restore G24 and B51. The components use native
history and runtime state. DashDOM also checks that every keyed button
keeps its original element reference through reordering.

## Angular HTTP clients

The separate [Angular HTTP app](angular-http/) asks the same two
questions with a new timetable. After the second click, the app imports
the lookup function and requests a JSON departure. All three versions
must display **Platform 4 at 11:34**. The plain fetch control reads
the JSON directly. Angular's XHR and Fetch backends also check the
status and content type before displaying it.

After building the fixtures below, run
`python -B scripts/check_angular_http.py target/release/dashdom`.
The [stored results](../../docs/results/framework-clients/) include
request counts, fixture hashes and a Chrome control.

## How the event checks work

All four fixtures use the same [page script](../../scripts/spa_events.py).
On the first click it records the event phase at the window, document and
button. Both the application handler and the probe receive that click.
The probe then imports a deliberately absent module, catches the rejection
and loads a different module that exports the fallback result. The expected
trace is

```text
window1 document1 capture2 target2 document3 window3 rejected recovered
```

Phase 1 is capture, 2 is the button itself and 3 is bubbling. The test
checks the visible trace, exact heading and URL, a single document load,
one request for the missing module and one for its replacement, in order.
This fallback is independent of the application route chunk. It checks
recovery from a rejected native import. Framework error boundaries and
general website compatibility require separate tests.

## Script loading and lifecycle regressions

Two additional [MCP integration tests](../mcp_stdio) use local HTTP servers
and need no npm archives. The dynamic script case checks fragment insertion,
source changes, duplicate prevention, CSP, scripts disabled, inert markup and
load failures. The lifecycle case inserts a chunk in a microtask, exercises
a thrown exception and a missing script, and extracts content fetched by an
idle callback after `pageshow`. The [engine specification](../../docs/SPEC.md#engine-and-compatibility)
describes the supported events and task limits.

```sh
cargo test --locked --test mcp_stdio -- dynamic_scripts:: lifecycle::
```

## Run

Use Python 3.11+, Node 24 and npm 11 from the repository root. Build the
DashDOM executable first. On Windows append `.exe` to its path.

```sh
cargo build --locked --release
python -B scripts/check_spa_builds.py target/release/dashdom --build
```

The explicit `--build` step copies these sources and the dependency lock
into `target/spa-builds`, runs `npm ci --ignore-scripts --no-audit --no-fund`
and invokes the selected local build scripts. It needs registry access or
a populated npm cache. Next.js telemetry is disabled for the build.
Dependencies and generated output stay under the ignored target directory.

Omit `--build` to reuse compiled output. Select `--framework angular` or
`--framework next` for one case. Both scripts can compare installed
desktop browsers via Python Playwright. Use `--browser edge` (or `--edge`),
`--browser chrome` or `--browser firefox`. Repeat the flag to run several.
Supply `--chrome PATH` for a specific Chrome executable. Playwright's
Firefox must already be installed. Prepare the React and Vue archives as
described in the [development guide](../../docs/DEVELOPMENT.md#framework-fixtures).

```sh
python -B scripts/check_spa_builds.py target/release/dashdom --browser edge --browser firefox
python -B scripts/check_frameworks.py target/release/dashdom target/framework-lab --browser chrome
```

The driver serves only fixture content on a temporary loopback port.
It starts a fresh local DashDOM MCP process with private networking enabled
for each fixture. Use only trusted local builds. Every engine must pass
the same trace and navigation checks. Any failure returns a nonzero exit
status. The default CI commands run DashDOM alone.
