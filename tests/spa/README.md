# Single-page app navigation and event checks

This is a diagnostic suite. A failure is a compatibility result. Both
checks require a real client-side mount, a click on **Take G24**, an
updated heading and a URL ending in `/?train=G24` with no document reload.

- Angular 21.2.25 uses a standalone component, a signal and native history.
  The Angular compiler and linker compile the application and libraries
  ahead of time. esbuild produces a module for the browser.
- Next.js 16.5.3 uses the Pages Router, React 19.3.1 and a webpack static
  export. The initial document contains only a loading message. The button
  appears after hydration, then shallow routing updates the query string.
  Back and Forward must restore both the heading and the URL. The test
  checks this with the same document and no additional import requests.

Next.js calls `window.scrollTo` while restoring a route. DashDOM accepts
window and element scroll methods, including `scrollIntoView`, as no-ops.
Without layout the scroll offsets stay at zero and no scroll event fires.
Angular's signal in this sample does not observe history traversal, so
its test ends after the initial route change.

The [React and Vue exercises](../../scripts/check_frameworks.py) run the
same event checks. Their navigation test includes two selections, Back
twice and Forward once. DashDOM also checks keyed node identity after
each update.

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
It exercises native dynamic imports alongside framework navigation. The
frameworks' own chunk loaders and error boundaries need separate coverage.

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
