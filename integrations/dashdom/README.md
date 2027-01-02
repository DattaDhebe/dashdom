# Does this page need JavaScript?

Check one expected value before choosing a reader for a recurring task.
The optional workflow in this checkout uses the
[DashDOM v2.2.0 executable](https://github.com/DattaDhebe/dashdom/releases/tag/v2.2.0)
and Python 3.11+ with no additional packages. Run these commands from the
repository root. Replace `python` with `python3` if needed. Use
`--dashdom /path/to/dashdom` to specify a trusted executable outside PATH.

## Try two public pages

Only run these commands if you approve access to the linked pages.

```sh
python integrations/dashdom/needs_javascript.py --approved-example train
python integrations/dashdom/needs_javascript.py --approved-example install
```

| Page and selector | Expected text | Initial match | Updated match | Simplest mode |
| --- | --- | --- | --- | --- |
| [Train with both filters](https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free) · `#result` | G24 · 08:15 → 08:45 · Platform 3 | No | Yes | JavaScript |
| [Installation guide](https://dattadhebe.github.io/dashdom/install.html) · `h1` | Install DashDOM | Yes | Yes | Static |

These results were reproduced using the public URLs on Windows x64 with
DashDOM v2.2.0. The train's initial text is `Loading timetable…`. Query
parameters select the two filters when the scripts start. No form is
submitted. The documentation heading is already in the response.

To apply the same test to a different page, provide an approved HTTPS URL,
a unique CSS selector and the expected visible text. Use a public DNS name
on the default port. The helper lowercases the host and removes an explicit
`:443`. It preserves path and query case. Keep credentials, signed URLs, tokens and private
content out of arguments, shell history and logs.

```sh
python integrations/dashdom/needs_javascript.py --approved-url "https://dattadhebe.github.io/dashdom/install.html" --selector "h1" --expected "Install DashDOM"
```

The JSON includes a reproduction command. For a custom page it references
the original inputs via `APPROVED_URL`, `SELECTOR` and `EXPECTED` in a POSIX
shell. Set them locally from the approved inputs. This avoids echoing
arbitrary URLs or scraped content. On PowerShell pass the three original
arguments as shown above.

| Outcome | Meaning |
| --- | --- |
| `present_initially` | The original HTML provides the value. Prefer a static read. |
| `observed_only_after_scripts` | The value appeared in the updated DOM. Use JavaScript for this extraction. |
| `absent_in_both` | Neither observation matched. Check the selector, expected text and readiness. No mode is recommended. |
| `inconclusive` | Evidence was incomplete. No mode is recommended. Check the reason before trying again. |

The first three outcomes exit 0. Inconclusive exits 1 and invalid arguments
exit 2. The comparison is case-sensitive after whitespace normalization.
It checks the selected element's text, never the whole page or Markdown.
An empty match list and a wrong value are distinguished by `elements`.
An initial match still permits a static read if later scripts replace it.

## Evidence and boundaries

The workflow uses `crawl --javascript --compare-static --recover-scripts`.
DashDOM constructs the static control and the scripted page from **one
document response** with the same headers. It honors robots.txt, allows
anonymous same-origin GETs, limits the crawl to one page at depth zero
and permits up to eight script subrequests. It asks for 300 ms of quiet
and stops the process after 30 seconds. It has no action, form submission,
profile, cookie import, private-network or alternate-origin options.
Approve scripts and the associated reads before running it.

Reported blocks, missing counters, script issues (even recoverable ones),
timeouts, a different URL, multiple matches and truncated text are inconclusive.
The observed DOM can still change after the quiet interval. v2.2.0's
crawl report can miss failures handled by page code in Fetch, XHR,
dynamic imports, dedicated workers and EventSource, as well as exceptions
inside isolated callbacks. The development build counts rejected fetches and
XHR, denied or failed dynamic imports (including evaluation errors),
HTTP errors and script exclusions by document policy, plus unhandled page promise
rejections outstanding at extraction, in [comparison mode](../../docs/CRAWLING.md).
The comparison also records worker and event stream failures delivered
to the page. A clean stream ending or an intentional cancellation alone
does not count as a failure. An observer, custom element or IndexedDB handler can write the answer and
then throw. The development comparison records the exception and returns
**inconclusive** even if the selector still finds the expected text.
If other evidence shows a blocked request or script failure,
report **inconclusive** even when the text matched. Separate navigations
can return different HTML. Without proof of equivalent input, report
inconclusive. A match says nothing about visual layout or the whole site.

## Use from an MCP host

The default full plugin still launches `dashdom mcp`. To run just this
check, configure a separate local stdio tool with the following command,
using absolute paths on your machine. The operator pins **one URL** when
starting the process. The caller can supply only the selector and text.

```json
{
  "mcpServers": {
    "page-check": {
      "command": "python",
      "args": [
        "/path/to/dashdom/integrations/dashdom/needs_javascript_mcp.py",
        "--dashdom", "/path/to/dashdom-executable",
        "--approved-url", "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free"
      ]
    }
  }
}
```

Call `dashdom_needs_javascript` with
`{"selector":"#result","expected":"G24 · 08:15 → 08:45 · Platform 3"}`.
Read `structuredContent.outcome`, `initial`, `updated`, `simplest_mode`
and `reproduce`. An inconclusive response includes `reason` in place of
the match flags. Close stdin when finished. This adapter wraps the same
crawler. Full MCP navigation on arbitrary URLs does not have the same
GET-only restriction. The [Reader](../dashdom-reader/) remains script-free.

## Replay without internet access

```sh
python -B integrations/dashdom/test_needs_javascript.py --dashdom /path/to/dashdom
# Run this second command only with a current development build.
python -B integrations/dashdom/test_needs_javascript.py --dashdom /path/to/development/dashdom --development
```

The suite serves the actual train and installation pages on an ephemeral
loopback port. The tests restrict the executable to that origin and reject
unexpected requests. They check the CLI crawl and optional tool against
the existing full server's `dashdom_navigate`, `dashdom_extract` and
`dashdom_network` in separate sessions on reviewed fixtures. The server
hashes the exact HTML it sends. The changed-source test varies only a
comment and requires an inconclusive result. Another fixture puts the
answer in the ninth output after the Markdown preview's eight results.
The selector still finds it. Failure cases include a throwing script,
blocked sources, a page attempting to submit a form and a simulated
process timeout. The development check also tests a script that catches
a failed import while the expected answer remains visible. The CLI and
MCP comparisons both reject an apparent match when a worker or event
stream returns HTTP 404 and the page handles the error. The suite verifies
three callback failures with initial or newly written matches and checks
that ordinary crawls still deliver the answer.

## Draft evidence for the Awesome Copilot maintainers

For review only. See [feedback on #7573](https://github.com/github/awesome-copilot/issues/7573#issuecomment-8172398100).

> The plugin now includes a repeatable decision before choosing an
> extraction mode. Run the two example commands above with DashDOM v2.2.0.
> One document GET supplies the control and the scripted DOM, so a changing
> page between requests cannot explain the result. The train needs scripts
> for the departure. The install heading works without them. The local
> replay also catches a result missing from Markdown and refuses a conclusion
> when the source changes. These checks are reproducible without a graphical
> browser or a model account. They require a separate DashDOM installation
> and Python. Playwright remains appropriate for screenshots, layout and
> interactions requiring a graphical browser. The evidence is limited to
> these cases and does not establish general browser compatibility.
