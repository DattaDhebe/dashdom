# Locator attribute and input state checks

Two baseline checks distinguish absent attributes, empty attributes and
edited values. In [the fixture](board.html), `#stop` starts with both
`data-flag=""` and `value=""`. After a fill, `inputValue()` returns `Kyoto`
while `getAttribute("value")` still returns the empty string.

## Opt-in attribute read

The source worker accepts one optional `locator_attribute` string on
`dashdom_extract` with `locator: true`. The allowed names are `value` and
a single lowercase ASCII `data-*` name up to 64 bytes. Selectors, lists,
wildcards and sensitive names are rejected. For example, after filling
the public field in the fixture, this request retrieves its HTML default
and live text in the same revision.

```json
{"selector":"#stop","locator":true,"locator_attribute":"value"}
```

The row contains `attributes.value` for a public input with an explicit
default and `value` for its live text. The worker omits missing or protected
attributes. Empty custom markers are available on eligible elements.
The existing `data-testid`, `data-test-id` and `data-test` fields remain
available. Asking explicitly for `data-state` also returns the status words
`pending`, `loading`, `ready`, `error`, `idle`, `open`, `closed`, `active`,
`inactive`, `disabled` and `enabled` outside input, textarea, select and
option elements. Other nonempty custom data remains withheld. The worker
rejects `data-code` as sensitive, including the station codes in `read.all`.
The matrix retains this test and records the limitation. The 4 KiB attribute limit, 16 KiB
live value limit and normal locator page limits still apply.

The bridge passes the requested name on each revision-bound batch for
direct attribute reads and attribute assertions. Ordinary locator queries
retain their existing response shape. Older workers can omit the requested
field. The bridge never infers a value from a selector match.

## Text and filtered markup

`textContent` includes hidden notes. `innerText` skips hidden descendants
and collapses ordinary HTML whitespace without calculating layout. A
locator request can opt in to `locator_markup: true` for `inner_html`.
The worker bounds each fragment to 32 KiB and keeps its existing 384 KiB
locator page limit. It escapes text and selected public attributes and
omits scripts, event handlers, comments, embedded documents, navigation
URLs, private controls and field values. Oversized fragments fail the read.
This filtered view cannot reproduce arbitrary original HTML.

Simple fragment links keep their literal value in `getAttribute('href')`
and their resolved URL in the `href` property. Accessible descriptions use
up to 16 ordered `aria-describedby` references on the same revision and
reject truncated results. The `:checked`, `input:checked` and `option:checked`
queries consult live form state.

## Separate live edits from markup

The document tracks edited inputs and text areas by node. JavaScript
`.value`, typing, clearing and filling share a mutation path that charges the
existing budget and advances the revision. Locator values, validation and
form submission consult this same live state.

Attribute reads, `defaultValue` and CSS attribute selectors use markup.
Changing or removing the attribute updates the default. It affects the
live value only while pristine. Text areas use their child text as the
default. A successful reset clears edits for the form's current controls,
including externally associated fields. It also clears the live checkbox,
radio and option overrides. A cancelled reset preserves edits.

## Acceptance tests

1. Both clients distinguish empty `data-flag` from missing `data-other`.
2. Fill a field with an empty default. Verify the live text, original empty
   attribute and submitted live value. Repeat with a missing default and
   a nonempty default, checking CSS matches against the initial markup.
3. Change the default before and after editing. Verify the dirty value
   survives until reset, then follows the new default.
4. Check protected fields and sensitive custom data never expose values.
   Reject invalid names, oversize values and stale revisions across batches.
5. Re-run the unchanged [matrix](v1.tsv) and verify clients that omit the
   additional parameter receive the existing response shape.
