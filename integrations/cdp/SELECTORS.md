# Playwright locators and live DOM reads

Use Playwright 1.66.1 through the [CDP bridge](PLAYWRIGHT.md) with a
matching worker. This guide describes v1.3.0. For earlier
behavior, see the [v1.1.0 locator guide](https://github.com/DattaDhebe/dashdom/blob/v1.1.0/integrations/cdp/SELECTORS.md).
The [paired matrix](matrix/README.md) runs Python and Node against the
same local pages. Check the [recorded results](../../docs/results/playwright/README.md)
or [browse individual checks](https://dattadhebe.github.io/dashdom/playwright.html)
for the tested scope.

The examples use Python's async client. The first uses the loopback page
in [test_selectors.py](test_selectors.py).

```python
import re
from playwright.async_api import expect

east = page.locator("#east")
await expect(east.locator("xpath=./li[2]")).to_have_text("Osaka 3")
await expect(page.locator("//ul/li[1]")).to_have_count(2)
await expect(page.locator("xpath=(//li)[2]")).to_have_text("Osaka 3")
await expect(page.get_by_role("button", name=re.compile(r"^book\s+\d+$", re.I))).to_have_count(1)

await page.locator("//button[@data-testid='book-12']").click()
await expect(page.locator("//output")).to_have_text(re.compile(r"^D.ne$"))
```

## XPath

Only element selections are supported. Query results use document order
and deduplicate references. An unscoped path starts at the document.
A path chained from a locator starts at each matching element. Use
`xpath=` for paths that Playwright does not detect automatically.

| Form | Examples |
| --- | --- |
| Steps and scopes | `/html/body`, `//li`, `.//li`, `./*`, `..` |
| Axes | `child`, `self`, `parent`, `ancestor`, `ancestor-or-self`, `descendant`, `descendant-or-self`, `preceding-sibling`, `following-sibling` |
| Position | `[2]`, `[last()]`, `[last()-1]`, `[position() <= 2]`, `(//li)[1]` |
| Attributes | `[@hidden]`, `[@id='east']`, `[contains(@class,'start')]` |
| Text | `[normalize-space(.)='Nara 7']`, `[starts-with(text(),'Kobe')]` |
| Conditions | `[@class='stop' and not(@hidden)]`, `[@id='east' or @id='west']` |
| Nested filters | `locator("ul").filter(has=page.locator("xpath=./li[@hidden]"))` |

Each step applies predicates in axis order. `//ul/li[1]` selects one
item per list. `(//li)[1]` selects one item across the document.
Only one outer path group is supported. Use one XPath part inside a
`has` or `has_not` filter.

The engine reads the same sanitized revision as other locators. Only
[exposed attributes](locator_xpath.py) can be queried. For anchors,
simple fragment links retain their literal `href`. Other links use
DashDOM's resolved and redacted URL. Private form values,
script bodies and other masked text remain unavailable. The dot reads
aggregate text. Use `text()` on leaf elements only. Direct text-node
boundaries of mixed content are unavailable. A text predicate fails on a
truncated value. Unions, namespaces, node-set expressions inside
predicates, arbitrary functions and attribute or text-node results are
unsupported.

CSS and XPath scans allow at most 1,000 elements. Role and text queries
filter batches of up to 100 elements and retain up to 1,000 candidates.
The source bridge extends this to label, placeholder, title, alternate
text and test ID locators. A narrow query can find a field after the
first 1,000 elements. An `or_()` union keeps document order and accepts
up to 1,000 distinct matches. All steps share a 32-call budget and one
revision. A truncated text candidate fails the lookup unless a confirmed
matching descendant rules out that ancestor. XPath has a 4,096-character
limit, 256 tokens, 32 expanded steps and a 250,000-unit traversal and
comparison budget.

## Regular expressions

Text, accessible name, label, test ID, exposed attribute and text filter
selectors accept patterns. Regex expectations include text, title,
URL and attribute comparisons. The bridge runs boolean searches against
the exposed string. It uses a bounded [Thompson automaton](locator_patterns.py)
with no client-side code execution or regex backtracking.

- Supported forms include anchors `^` and `$`, dot, alternation, groups
  including `(?:...)`, ranges, negated classes, `\d`, `\s`, `\w`, their
  uppercase complements, `\b` and `\B`.
- Repeats include `*`, `+`, `?`, `{n}`, `{m,n}` and `{m,}`. Explicit
  counts stop at 64. Greediness has no effect on a boolean search.
- Flags are `i`, `m`, `s` and `u`. Matching uses Unicode code points
  with per-character case folding and ASCII digit and word classes.
  Unusual Unicode case equivalences and UTF-16 code-unit behavior can
  differ from JavaScript.
- Lookarounds, backreferences, Unicode property escapes and inline flags
  are rejected. Capture data is unavailable.
- Patterns allow 256 characters, 12 grouping levels, 24 entries per
  character class, 2,048 compilation visits and 384 program states.
  Inputs allow 16,384 characters. Each selector resolution or expectation
  has a shared 1,000,000-visit regex budget across its rows.

Unsupported syntax and exhausted budgets return a locator error. The
bridge never falls back to evaluating an expression from the caller.

## Playwright CSS

Use the [matching bridge and executable](PLAYWRIGHT.md) for CSS extensions.
The parser comes from Playwright. The bridge resolves the parsed steps
against one document revision without evaluating client JavaScript.

```python
stops = page.locator('ul:has(> li:text("Kyoto")) > li:visible')
await expect(stops).to_have_text(["Kyoto 12", "Osaka 3"])
await expect(page.locator(':nth-match(li:visible, 2)')).to_have_text("Osaka 3")
await page.locator('button:has-text("book"):visible').click()
```

- `:has-text("book")` includes descendant text. `:text("book")` selects
  the smallest matching elements. Both normalize whitespace and ignore case.
- `:text-is("Buy")` tests each direct text run for a case-sensitive,
  whitespace-normalized match. In `<button>Buy <b>now</b></button>` the
  button matches `Buy`. Use the matching worker to preserve text boundaries.
  More than 64 direct runs fails this read.
- `:text-matches("^book", "i")` uses the bounded regular expression
  engine above. `:nth-match(selector, n)` counts from one.
- Combine `:visible`, `:has()`, `:is()`, `:where()` and `:not()` with
  child, descendant, adjacent sibling and subsequent sibling combinators.
  Comma groups remove duplicates in document order. Layout predicates
  such as `:near()` remain unsupported.
- In v1.2.1, `:checked`, `input:checked` and
  `option:checked` use live checkbox, radio and selection state.
  An attribute selector such as `[checked]` still reads the markup.

CSS extensions allow up to 20 steps including nested selector lists,
eight functions per step and three levels of nesting. They share the
same scan and comparison budgets as other parts of the locator.

## Scoped locators

Locators resolve again when used. A stored `first` or `last` can point
to a different item after the page inserts a sibling. Use `filter` to
combine descendant and text conditions, `and_` for an intersection or
`or_` for a union. Single-target actions need one current match.
The [element fixture](matrix/elements.html) contains a cancelled journey
and two buttons named Reserve.

```python
departures = page.locator("#departures li")
boarding = departures.filter(has=page.get_by_role("link"), has_not_text="Cancelled")
await expect(boarding).to_have_attribute("id", "boarding")
reserve = page.get_by_role("button", name="Reserve", exact=True)
await expect(reserve.and_(page.locator(".action:not([disabled])"))).to_have_count(1)
```

Pass a locator to `locator()` to evaluate it separately under each
matched parent. For example, on a page with several lists these calls
collect the second item from each list and find the lists that have
at least two items.

```python
lists = page.locator("ul")
second = page.get_by_role("listitem").nth(1)
items = await lists.locator(second).all_inner_texts()
await expect(lists.filter(has=second)).to_have_count(len(items))
```

`has` and `has_not` apply nested positions within the candidate's
subtree. `:scope` denotes the current element. Chained CSS can select
direct children with `> li` or `:scope > li` and continue with child
or descendant steps such as `:scope > li span`. Each matched parent
provides its own scope for CSS extensions and positions.
One resolution allows 250,000 scoped candidate and root
visits. Descendant queries on element handles check the handle's
original revision. Reacquire a stale handle after the page changes.
Each document keeps at most 256 handles and 4 MiB of serialized handle
data. `element_handles()` returns at most 100 matches at once.

Selectors operate within one document. To enter an eligible child, start
with `page.frame_locator("#departures")` on the [window fixture](matrix/windows.html).
Call `frame_locator("#details")` on that scope to enter the nested child.
The [frame guide](matrix/FRAMES.md) covers origin checks, lifecycle and
budgets. Popups have their own page and locator scope. Use the page
returned by [the popup event](PLAYWRIGHT.md#frames-and-popups). With the matching development worker, CSS,
text, role and label queries can enter connected open shadow roots.
`page.locator("#ticket #actions button")` crosses two hosts in the
[example](matrix/shadow.html). Labels, ID references and sibling
relationships remain local. XPath stays in the tree where it starts.
Use `host.filter(has_text="Weekend board")` to include open-root text.
`host.text_content()` still reads only the host's own DOM. A union visits
each host's light children and open shadow children before the next sibling.
Closed roots and detached components remain unavailable.

`get_by_label` requires an associated native label, `aria-label` or
resolved `aria-labelledby`. The source bridge resolves labels across
batches, even when the label follows its field or lies outside a scoped
locator. The first element with a matching ID owns an explicit label
if that element is labelable. A wrapping label applies only to its first
labelable descendant. A button's own text can still match
`get_by_role("button", name=...)`. Name calculation uses the engine's
bounded markup model.

## Live text and markup

On the [element fixture](matrix/elements.html), choose a read by the
content you need. The worker excludes protected fields and script content.

```python
station = page.locator("#station")
assert await station.inner_text() == "Kyoto"
assert "staff only" in await station.text_content()
assert "<strong>Kyoto</strong>" in await station.inner_html()
assert await page.locator("#codes li").all_text_contents() == ["Kyoto", "", "Nara"]
```

| Read | Development behavior |
| --- | --- |
| `inner_text()` and `all_inner_texts()` | Omit hidden descendants and collapse ordinary HTML whitespace. No style or layout calculation. |
| `text_content()` and `all_text_contents()` | Keep hidden notes, whitespace and empty entries in document order. |
| `inner_html()` and `page.content()` | Return filtered live markup. The page form wraps the document element's contents in `<html>`. Oversized fragments fail. |
| `evaluate()` and `evaluate_all()` | Read an allowed property, literal attribute, collection length or a one-property map. Arbitrary callbacks are rejected. |

Text reads have a 4,000-character limit per element. Filtered markup
is limited to 32 KiB per fragment and omits comments, scripts, event
handlers, embedded documents, navigation URLs, private controls and field
values. For a link with `href='#north'`, `get_attribute("href")` can
return `#north` while `evaluate("el => el.href")` returns the resolved URL.
Use the [input state guide](matrix/INPUT-STATE.md) for the worker limits.

An attribute read can distinguish an empty public marker from an absent
attribute. Only eligible public values are returned. A missing result
can also mean that a value was withheld. Arbitrary nonempty custom data
is unavailable. The worker exposes test IDs and selected `data-state`
words such as `pending` and `ready` on eligible elements. The matrix
keeps `read.all` as a known gap because that assertion asks each row for
`data-code`, a protected name. Enumerating locators leaves this rule intact.

## Accessibility assertions

Use `to_match_aria_snapshot` on the page or a locator. The following
example uses the [locator fixture](test_locators.py).

```python
await expect(page).to_match_aria_snapshot("""
    - main:
      - heading /Sta.*/ [level=1]
      - textbox "Destination":
        - /placeholder: Search stations
      - checkbox "Notify me" [checked=false]
      - button "Cancel" [disabled]
""")
await expect(page.get_by_role("list")).to_match_aria_snapshot("""
    - list:
      - /children: deep-equal
      - listitem: Kyoto
      - listitem: Osaka
""")
```

The stock client parses the expected YAML. The bridge compares roles,
names, text, link URLs, placeholders and exposed states against its
markup-based accessibility tree. An omitted name matches any name.
Slash-delimited patterns use the same bounded regex engine as locators.
Matching searches the selected subtree. Children match in order and can
have unrelated siblings between them. `/children: equal` requires the
same immediate children in order. `deep-equal` applies this recursively.
`contain` allows extra children again at the specified level.

Templates are limited to 128 nodes, 12 nested levels and 25,000 node
comparisons per attempt. Unsupported template fields and regex features
return errors, including in negated assertions. Snapshots omit frames,
layout, hidden subtrees and some mixed inline text. Native input
indeterminacy is unavailable. Role-based checkboxes can expose
`aria-checked="mixed"`.

For targeted checks, `to_have_accessible_name` follows live label changes.
`to_have_accessible_description` reads up to 16 ordered
`aria-describedby` references in one revision and rejects truncated text.
Use retrying assertions for delayed attachment, focus, state, text,
attribute, class, count and selection changes. A list passed to
`to_contain_text` must match in order. `to_have_text` with a list checks
the full sequence. The [assertion cases](matrix/elements.py) include
positive and negated checks.

## Form state and properties

On the [board fixture](matrix/board.html), the HTML value stays empty
after the field is edited. The current value is used for validation and
form submission.

```python
field = page.get_by_label("Destination")
assert await field.get_attribute("data-flag") == ""
assert await field.get_attribute("data-other") is None
await field.fill("Kyoto")
assert await field.input_value() == "Kyoto"
assert await field.get_attribute("value") == ""
```

Typing, clearing, filling and page script edits affect the live value.
Changing the markup updates the live value only until the first edit.
A successful form reset restores defaults. A cancelled reset preserves
the edits. Activating an associated label can toggle an enabled checkbox.
Cancelling the label click prevents that default action. Use
`select_option` with a list to edit a multi-select and `to_have_values`
to check the selection in option order. Duplicate values can make a
label or index ambiguous.

`to_be_editable(editable=False)` tests the effective editable state.
`to_have_js_property` and simple property projections read exposed
DOM properties, including `required`, `multiple`, `readOnly`, select
`length` and `selectedIndex`. The index follows the live selection
and is -1 for no selection. A field inside a disabled fieldset can
pass `to_be_disabled()` while its own `disabled` property is false.
Private field values and arbitrary JavaScript remain unavailable.

## Check locally

With the [bridge dependencies](PLAYWRIGHT.md) installed, run from the
repository root. Use `target/release/dashdom.exe` on Windows.

```sh
python -B integrations/cdp/test_selectors.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_locators.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_actions.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_element_reads.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_frames.py --dashdom target/release/dashdom -v
python -B integrations/cdp/test_popups.py --dashdom target/release/dashdom -v
```
