# XPath and regex locators

Use Playwright 1.66.1 through the [CDP bridge](PLAYWRIGHT.md). The examples
use the loopback page in [test_selectors.py](test_selectors.py).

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
`href` uses DashDOM's resolved and redacted link. Private form values,
script bodies and other masked text remain unavailable. The dot reads
aggregate text. Use `text()` on leaf elements only. Direct text-node
boundaries of mixed content are unavailable. A text predicate fails on a
truncated value. Unions, namespaces, node-set expressions inside
predicates, arbitrary functions and attribute or text-node results are
unsupported.

A scan allows at most 1,000 elements and 32 extraction calls on one
revision. XPath has a 4,096-character limit, 256 tokens, 32 expanded
steps and a 250,000-unit traversal and comparison budget.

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

## Check locally

With the [bridge dependencies](PLAYWRIGHT.md) installed, run from the
repository root. Use `target/release/dashdom.exe` on Windows.

```sh
python -B integrations/cdp/test_selectors.py --dashdom target/release/dashdom -v
```
