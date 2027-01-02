# The train the agent couldn’t see

The first train with bike space and step-free access left at 08:15 from
Platform 3. DashDOM v2.1.0 could extract that departure four times out of
four. An agent reading the Markdown preview missed it all four times.

Both calls used the same timetable URL. The interesting question was where
the answer disappeared between a successful script and the text an agent
could read.

## Follow one value through the browser

The [timetable](routes.html) starts with this element, shown with its
accessibility attributes omitted for brevity.

```html
<output id="result">Loading timetable…</output>
```

The URL supplies two `features` values. The page loads the
[schedule](routes.js), filters it for both requirements and writes the
first matching departure into that element. No click is necessary.

With [DashDOM v2.1.1](INSTALL.md) on your path, compare the initial text,
the updated element and the actual preview. Quote the URL so the shell
passes both filters.

```sh
dashdom navigate "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free" --extract "#result" --no-js
dashdom navigate "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free" --extract "#result"
dashdom navigate "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free" --markdown
```

Read `elements[0].text` in the first two responses. It changes from
`Loading timetable…` to `G24 · 08:15 → 08:45 · Platform 3`. The third
response includes the following [recorded excerpt](results/launch/train/windows-x64.json)
from the Windows x64 release on 1 January 2027.

```markdown
## Results

- G24 · 08:15 → 08:45 · Platform 3
```

Each CLI command opens a fresh page. To rule out differences between
requests, the offline check also uses a single MCP session per mode.
It calls `dashdom_navigate` with `view="markdown"`, keeps the returned
Markdown, then calls `dashdom_extract` on `#result` without navigating
again. The old release still had the correct element and the missing
preview line in that same document.

## How the preview lost a departure

The [old preview](https://github.com/DattaDhebe/dashdom/blob/v2.1.0/src/document/overview.rs)
used a bounded overview with the first eight article blocks and structured
items such as controls. Here the article supplied “First matching departure”
and the controls listed “Find trains”. The text in the adjacent `<output>`
fell outside those selected blocks. Waiting longer would leave the same
selection of text.

The [change](https://github.com/DattaDhebe/dashdom/commit/1df37543d413ff1c748cc2ba78a588e0620c0f7b)
keeps track of the text nodes already represented by the article. A pass
over the light DOM collects additional text and reserves a separate budget
for results. It recognizes `<output>`, status and alert roles, and polite
or assertive live regions. This lets a short result survive a long list
of instructions without repeating text already present.

The [v2.1.1 implementation](https://github.com/DattaDhebe/dashdom/blob/v2.1.1/src/document/overview.rs)
allows up to eight supplementary results, with a 512-character preview
limit per item. Hidden text and editable values have exclusion rules.
Use a selector when you need a specific field. In tests, also assert the
consumer’s actual response. A DOM-only test would have passed on both
versions.

## Two different checks

The [original public observations](results/mcp-reads/observations.csv)
and [release rerun](results/mcp-reads/v2.1.1.json) used the same
[expected answers](results/mcp-reads/cases.json) on 31 December 2026.
The selector checked the first match. The Markdown check looked for the
train ID, both times and the platform.

| Windows x64 | Train selector | Train Markdown | All eight URLs, both modes, four rounds |
| --- | ---: | ---: | ---: |
| v2.1.0 | 4/4 | 0/4 | 52/64 |
| v2.1.1 | 4/4 | 4/4 | 64/64 |

Four of the twelve recovered checks came from this train. The other eight
came from a [different page using document.write](results/v2.1.1/README.md).
This small study included five DashDOM documentation URLs. It cannot
establish general web compatibility or browser speed.

For a controlled comparison, on 1 January 2027 we served the same two
local files to both pinned Windows x64 binaries. Each scripted run
returned exactly the same selector text. In fresh sessions, the v2.1.0
Markdown was 850 UTF-8 bytes and omitted the departure. The 1,169-byte
v2.1.1 response included it. Those lengths refer to this one fixture and
fresh sessions. The [local capture](results/launch/train/preview-regression.json)
contains the full responses, executable hashes and fixture hashes.

## Reproduce it offline

From a checkout with Python 3.11+, inspect the frozen public counts and
local comparison without opening any page.

```sh
python -B scripts/check_contributing.py
```

For a fresh comparison, first verify the Windows x64 ZIPs from
[v2.1.0](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.0) and
[v2.1.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1) against
their published checksums. Extract each into its own directory. In
PowerShell, run this from the checkout with the two executable paths.

```powershell
python -B scripts/check_contributing.py --before .\v2.1.0\dashdom.exe --after .\v2.1.1\dashdom.exe
```

The [checker](../scripts/check_contributing.py) verifies executable hashes
against the [old](results/v2.1.0/packages.json) and [new](results/v2.1.1/packages.json)
package records. It starts a temporary loopback server, restricts the
browser to that origin and tests both modes via CLI and MCP. It checks
the exact DOM value and the full historical Markdown. Use
`--save .\fresh-train.json` for a separate capture in a new file.
For a single current executable on Linux, macOS or Windows, follow the
[short regression check](../CONTRIBUTING.md).

## A 30-second demonstration

Open the [recorded comparison](index.html) and the
[old and new responses](results/launch/train/preview-regression.json)
before starting. Label the demo as a replay of the Windows x64 builds on
1 January 2027.

| Time | Show | Say |
| --- | --- | --- |
| 0–7 s | The two filters and the `--no-js` result | “I need a bike space and step-free access. The HTML still says loading.” |
| 7–15 s | v2.1.0, `runs.on.extract` and `mcp.markdown` | “The script found G24. The agent got a list of controls and no departure.” |
| 15–23 s | v2.1.1, the Results line | “The preview now saves room for live results. Platform 3, leaving at 08:15.” |
| 23–30 s | The offline check | “Check the element, then check the exact text your agent receives.” |

For a first run without a checkout, see the [Windows walkthrough](WINDOWS_TRAIN.md).
