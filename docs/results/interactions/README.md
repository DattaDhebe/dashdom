# JavaScript interactions on local pages

On 29 December 2026 we replayed three project pages on Windows 11 x64.
For each task the harness checked the initial state, performed an action
and checked the resulting text. A separate script-disabled read confirmed
that the final answer was absent from the original page.

[![DashDOM v1.0.0 completed two tasks. DashDOM source, Chrome, Edge and Firefox completed all three.](../../../assets/interactions.svg)](../../../benchmarks/compat/#verify-a-user-interaction-on-each-page)

| Page | Action and expected result |
| --- | --- |
| [Seat booking](../../booking.html) | Enter Mira in the Spanish form and confirm the seat. The receipt shows exactly one submission. |
| [Developer challenges](../../challenges.html) | Click Forms. The heading changes to “Fill the replacement field”. |
| [Train list](../../../tests/fixtures/template-list.html) | Click the second button created from a template. The receipt reads “Reserved 10:45”. |

The [release run](release.json) used an optimized Windows GNU build of
[v1.0.0](https://github.com/DattaDhebe/dashdom/tree/v1.0.0). The train
action failed there. The [source run](source.json) used a Windows GNU
debug build of [3a08c82](https://github.com/DattaDhebe/dashdom/commit/3a08c823f7c034ce18027e617f03cfed26200eeb).
Both report the same package version. The reports record the distinct
executable SHA-256 digests and matching page digests.

Chrome for Testing 159.0.8154.112, Edge 159.0.4402.78 and Playwright
Firefox 162.0.1 passed all three tasks in both runs. The diagram shows the
reference browsers from the source run. This comparison measures correctness
only. The local examples contribute zero public-site results.

See the [replay instructions](../../../benchmarks/compat/#verify-a-user-interaction-on-each-page)
and [harness](../../../benchmarks/compat/workflows.py) for the exact checks.
