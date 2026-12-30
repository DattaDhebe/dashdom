# Local web API comparisons

Run from the repository root with Python 3.11 or later. The first command
checks the comparison logic using simulated adapters. The second runs all
16 local documents against a built DashDOM executable.

```sh
python -B benchmarks/compat/test_web_api.py
python -B benchmarks/compat/web_api.py --dashdom target/release/dashdom
python -B benchmarks/compat/web_api.py --suite components --dashdom target/release/dashdom
```

For a paired comparison, install Playwright for Python and its Firefox
build beforehand and provide local Chrome and Edge installations. Append
`.exe` on Windows. Use `--chrome PATH` to select a Chrome for Testing binary.

```sh
python -B benchmarks/compat/web_api.py --dashdom target/release/dashdom \
  --browser chrome --browser edge --browser firefox
```

## What each case checks

The default suite covers observers and responses. Use `--suite components`
for eight independent [custom element cases](component_cases.py) covering
registration, constructors, upgrades, attributes, fragments, shadow roots,
templates and HTML replacement. Chrome and Edge can report a different
callback order during replacement. The runner counts that difference
as a mismatch and exits with an error even if DashDOM passes.

Each [fixture](web_api_cases.py) creates a single JSON array from the
observed values. The expected array stays outside the served HTML.

| Group | Behaviors |
| --- | --- |
| MutationObserver | Batched insertion and removal with sibling identity, attribute filters and prior values, text and comment changes, synchronous record draining, disconnect and re-registration, invalid observation options, callbacks that queue another mutation, document subtree observation |
| Response | Immediate `bodyUsed`, independent clones, repeated and failed reads, null versus empty bodies, `Response.json()`, URL-encoded data snapshots and invalid status combinations |

The [runner](web_api.py) serves inline HTML over loopback. It uses fresh
script-off and script-on reads of identical bytes with no external assets.
Each phase requires one document request. The initial read must lack
`output#done`. The scripted read waits up to four seconds for this element
and requires exactly one complete, case-sensitive answer after whitespace
normalization. A timeout, second request or unavailable requested browser
fails the case.

The JSON report binds the executable and the entire fixture suite with
SHA-256 hashes. It records versions and per-engine outcomes. A nonzero exit
code indicates a failure. `verified_by_all` counts cases passing in DashDOM
and every selected reference. It is null for a solo run.
`verified_by_all_four` requires Chrome, Edge and Firefox to be selected.

Save standard output as JSON for each of two builds. Check the results
offline from the repository root with the same suite revision.

```sh
python -B benchmarks/compat/web_api.py --compare before.json after.json
```

The comparison requires distinct executable digests, identical ordered
fixtures, the same reference versions and passing reference observations
in both reports. It checks each summary against its case rows and lists
gains and regressions. Any outstanding case produces a nonzero exit.
The command checks report consistency. It cannot establish how a binary
was built or confirm when an observation was made.

These are focused local API checks. They contribute zero public website
passes. They do not exercise network fetches, response streams, binary
bodies or the full set of DOM mutation algorithms.
