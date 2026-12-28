# Compiled single-page app checks

This is a diagnostic suite. A failure is a compatibility result. Both
checks require a real client-side mount, a click on **Take G24**, an
updated heading and a URL ending in `/?train=G24` with no document reload.

- Angular 21.2.25 uses a standalone component, a signal and native history.
  The Angular compiler and linker compile the application and libraries
  ahead of time. esbuild produces a module for the browser.
- Next.js 16.5.3 uses the Pages Router, React 19.3.1 and a webpack static
  export. The initial document contains only a loading message. The button
  appears after hydration, then shallow routing updates the query string.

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
`--framework next` for one case. With Python Playwright and Microsoft Edge
installed, add `--edge` to validate the same compiled files in Edge first.

```sh
python -B scripts/check_spa_builds.py target/release/dashdom --edge
```

The driver serves only the compiled fixtures on a temporary loopback port.
It starts a fresh local DashDOM MCP process with private networking enabled
for each fixture. Use only trusted local builds. Any failed DashDOM check
returns a nonzero status after both cases have run. A passing reference
browser check alone does not count as a DashDOM pass.
