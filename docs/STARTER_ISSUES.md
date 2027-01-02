# Three browser issues for maintainer review

These drafts are ready to review before filing. Each concerns a small DOM
operation on a [fictional station form](../tests/fixtures/route-controls.html).
The table shows Windows x64 observations from 1 January 2027. The
[v2.1.1 package record](results/v2.1.1/packages.json) identifies the DashDOM
executable. Chrome ran the same inline script without network access.

| Case | DashDOM v2.1.1 | Chrome 159.0.8154.112 |
| --- | --- | --- |
| `output` | `Loading\|G24\|true` | `G24\|Loading\|false` |
| `label` | `\|from` | `from\|to` |
| `options` | `missing` | `1\|2\|Harbor` |

Run the commands from a checkout using Python 3.11+. Substitute the path
to the release or your build. Windows users can use
`.\target\release\dashdom.exe`. Each command is an acceptance test that
**exits nonzero on the unmodified release**. Run it again after the fix.

## 1. Update displayed text when a script assigns output.value

The fixture starts with `<output>Loading</output>` and assigns
`departure.value = 'G24'`. A train search that uses this API leaves stale
text for an agent. Inspect the generic value accessors in
[web.js](../src/web.js).

Accept when the text is `G24`, the original default remains `Loading` and
the assignment adds no `value` attribute. Include a Rust regression for a
second assignment and check that input controls keep their behavior.

```sh
python -B scripts/check_starters.py --dashdom ./target/release/dashdom --case output
```

## 2. Reflect a label's htmlFor property

The station label starts with `for="from"`. Reading `label.htmlFor` and
assigning `'to'` should let a form move the label to a different field.
The current assignment leaves the attribute pointing to the old input.

Accept when the first read returns `from` and the updated `for` attribute
is `to`. Cover removal and a missing attribute in the Rust test. Keep
`<output for>` behavior separate.

```sh
python -B scripts/check_starters.py --dashdom ./target/release/dashdom --case label
```

## 3. Expose a live datalist.options collection

A script holds a reference to the station suggestions before appending
`Harbor`. The collection is missing. Look at the existing
[select option collection](../src/script/select.js) for indexed access.

Accept when the same collection changes length from one to two and
`item(1).value` reads `Harbor`. Cover removal and an out-of-range index
in the Rust test. Keep select-specific editing methods on selects.

```sh
python -B scripts/check_starters.py --dashdom ./target/release/dashdom --case options
```

## Check the reference

With Python Playwright and local Chrome, run
`python -B scripts/check_starters.py --chrome /path/to/chrome` to check
all three reference values. The [runner](../scripts/check_starters.py)
uses a fixed loopback fixture for DashDOM. The native tests use only the
Python standard library. Follow the [contribution guide](../CONTRIBUTING.md)
when proposing a change.
