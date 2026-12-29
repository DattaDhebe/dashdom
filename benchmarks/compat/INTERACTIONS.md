# Local JavaScript interactions

Run all 57 examples from the repository root. The first command needs Python
and a built DashDOM. The paired run also needs Playwright for Python, its
Firefox build, and installed Chrome and Edge. For Chrome for Testing, add
`--chrome /path/to/chrome`. Add `--progress` to follow results on stderr while
saving the JSON report from stdout.

```sh
python benchmarks/compat/interactions.py --dashdom target/debug/dashdom
python benchmarks/compat/interactions.py --dashdom target/debug/dashdom --browser chrome --browser edge --browser firefox
python benchmarks/compat/test_interactions.py
```

Each group has seven independent pages in [interaction_cases.py](interaction_cases.py).
The asynchronous group adds an eighth that requires the new MCP waits.
The fixtures contain synthetic data. They contribute **zero sites** to public
website coverage. These checks exercise specific behaviors on small pages.
They do not measure rendering, real network traffic, full Playwright parity,
framework compatibility or the percentage of websites supported.

| Group | Example actions |
| --- | --- |
| Checkout | Quote shipping, change workshops, submit an externally associated form |
| Editors | Insert a mention, find the first missing field, undo an edit |
| Catalog | Sort offers, filter titles, compare plans, merge stock |
| Fragments | Print badges, update an itinerary in a detached fragment, build an SVG legend |
| Events | Cancel a seat change, move a card during event capture, dispatch a keyboard shortcut |
| Routing | Share filters, traverse a form wizard, restore a cart from history |
| Preferences | Recover a draft, dismiss a notice, migrate saved settings |
| Asynchronous | Import valid rows, retry a transfer, cancel an upload, expire a seat hold |

[workflows.attempt](workflows.py) uses a fresh script-disabled control to
reject an already-present answer. Another fresh session with JavaScript on
must start at the specified output. The driver fills a named textbox on
23 pages, then clicks a named button on every page. DashDOM uses MCP for
these actions. Reference browsers use Playwright. Each final output must
match one complete expected text after whitespace normalization. A timeout,
unexpected navigation, additional request to the loopback server or wrong
result fails that case. Each phase serves a single inline document under
the existing replay content security policy.

On `delayed-pickup`, entering a store causes a disabled button to appear
and then become enabled. After the click, a provisional receipt containing
the expected text is replaced by the final receipt. This page opts in to
`wait_ms` before the action and a single exact match through a 40 ms quiet
interval. The deadline for each wait is four seconds. The reference run
uses Playwright locator waits and checks for intervening DOM mutations.

The JSON report binds the tested executable, pages, actions and expectations
with SHA-256 digests. It records browser versions, individual outcomes and
group totals. `summary.verified_by_all` counts passes shared by DashDOM and
every requested reference. It is null in solo runs. `verified_by_all_four`
is null unless all three references were requested. An unavailable requested
browser gets 57 failures. The command exits nonzero on any failure. The last
command above checks the fixtures and reporting offline with simulated
outcomes, separate from browser evidence.
