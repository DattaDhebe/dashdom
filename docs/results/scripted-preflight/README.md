# Can the browser read content created by JavaScript?

On 1 January 2027, all four engines identified **Albert Einstein** as
the author of the fourth quote on the [practice site](https://quotes.toscrape.com/js/).
The answer was absent from the static control in every engine.

| Engine on hosted Ubuntu 22.04 | [First trial](first.json) | [After the loader fix](quotes.json) |
| --- | --- | --- |
| DashDOM development build, version string 2.1.1 | Pass | Pass |
| Chrome 159.0.8154.58 | Failed | Pass |
| Edge 159.0.4402.55 | Failed | Pass |
| Firefox 162.0.1 | Failed | Pass |

All four executable hashes stayed the same. The three failures were in the
shared reference loader. The site serves a JavaScript resource with an
inline content disposition. The original broker rejected every disposition.
The [fix](https://github.com/DattaDhebe/dashdom/commit/fb31961b5cd1400b20ef3d88b6f7d1c60ad89714)
preserves a single inline disposition on a JavaScript response, optionally
with a simple filename. Attachments, ambiguous headers and pathnames
still fail.

## What counts as a pass

The [task](../../../benchmarks/compat/practice/quotes.json) specifies
`div.quote:nth-child(4) small.author` and an exact answer before collection.
Each engine gets one attempt per trial. A pass requires an initialized,
settled page with one document, one subrequest, zero clicks, zero reported
script issues and exactly one matching element after JavaScript runs.
The reports contain the answer digest. They exclude page text and scripts.

The [workflow](../../../.github/workflows/scripted-preflight.yml) verifies
all four engines first. An [initial setup run](https://github.com/DattaDhebe/dashdom/actions/runs/53126670604)
could not create the required namespace. The [next run](https://github.com/DattaDhebe/dashdom/actions/runs/53126788996)
rejected the Linux Edge version suffix. Both stopped before the website trial.
The [first live run](https://github.com/DattaDhebe/dashdom/actions/runs/53127146858)
and [second live run](https://github.com/DattaDhebe/dashdom/actions/runs/53128116229)
used the same task and browser versions. The runner leaves at least
60 seconds between engines. Timing includes network waits, process
startup and policy checks. These times cannot establish a speed ranking.

**Study credit is zero.** This is one unscored rehearsal. It does not
change the [100-site study](../web-reads/) or register a task in the
[planned 300-workflow study](../../../benchmarks/compat/ROSTER.md).
The task now qualifies for review. Registration and independent first
attempts must still follow the study protocol.

## Recheck offline

Use Python 3.11 or later from the repository root. The first command
returns exit code 1 because the references failed. The second returns 0.

```sh
python -B benchmarks/compat/preflight_scripted.py benchmarks/compat/practice/quotes.json --check docs/results/scripted-preflight/first.json
python -B benchmarks/compat/preflight_scripted.py benchmarks/compat/practice/quotes.json --check docs/results/scripted-preflight/quotes.json
```
