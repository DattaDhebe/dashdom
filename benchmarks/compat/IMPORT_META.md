# Local module resolution comparison

Use Python 3.11 or later. The first check uses simulated observations.
The second runs a local DashDOM executable. Append `.exe` on Windows.

```sh
python -B benchmarks/compat/test_import_meta.py
python -B benchmarks/compat/import_meta.py --dashdom target/release/dashdom
```

For a paired run, use previously installed Chrome, Edge and Playwright
Firefox with Playwright for Python. Add `--chrome PATH` to choose a local
Chrome for Testing executable.

```sh
python -B benchmarks/compat/import_meta.py --dashdom target/release/dashdom \
  --browser chrome --browser edge --browser firefox
```

The [fixture](import_meta.py) binds only to IPv4 loopback. DashDOM allows
only the fixture origin. Reference browsers intercept page requests and
block other destinations. Each phase uses a new process or browser context.

With scripts off the sole request must read the page and leave `pending`
in its output. With scripts on the only permitted GETs are the page,
`/entry.js` and its redirect target `/pkg/nested/main.js`, in order.
Resolving names must produce no extra asset requests.

The check compares eleven values against fixed expectations, including
the original entry URL, the final importer URL, a detached resolver,
nested and fallback scopes, longest-prefix matching, query and fragment
preservation, and a missing bare name throwing `TypeError`. It compares
absolute URLs before dropping the ephemeral origin from the report.

A nonzero exit means at least one selected engine failed. The JSON
includes the two request traces and failed checks per engine.
`verified_by_all` is null in a solo run. This fixture earns zero public
website credit.
