# Register and score a public workflow study offline

This tool reads local JSON and the frozen public read plan. It contacts no
sites, launches no browsers and provides no new website measurements.
The repository supplies 100 read definitions. The optional
[collector](COLLECT_ROSTER.md) supports all three cohorts on Linux.
Completing the study requires 200 more reviewed task definitions and
fresh first-attempt evidence.

## Before collecting

Use Python 3.11 or later from the repository root. Keep the study files
in a private directory outside the checkout. Create `../dashdom-study`
before running the example shell commands.

To prepare the plan one task at a time, use the optional
[offline review helper](REVIEW_TASKS.md). It checks for duplicates,
reports missing definitions and binds each task to its private review.
The following commands also support an independently reviewed plan.

```sh
python -B benchmarks/compat/test_roster.py
python -B benchmarks/compat/roster.py starter > ../dashdom-study/plan.json
python -B benchmarks/compat/roster.py register ../dashdom-study/plan.json > ../dashdom-study/pins.json
```

The starter intentionally fails registration. Complete it before running
the third command. Supply a new `run_id` with 8–64 lowercase ASCII letters,
digits, hyphens or underscores and a 40-character lowercase source
`revision`. For DashDOM, Chrome, Edge and Firefox, record numeric
`version` strings such as `1.5.0` and the SHA-256 of each executable in
`binary_sha256`. Digests use lowercase hexadecimal. The strict script policy
and original plan hash are fixed. Files are limited to 2 MiB apiece.

| Cohort | Entries | Required evidence |
| --- | ---: | --- |
| `legacy` | 100 | The reviewed selector and case-folded phrase from `live_workflows.plan()`. All original hosts, in original order, including earlier failures |
| `scripted` | 100 | Exact answer absent from the target in the same HTML response before scripts, then present once in the settled DOM |
| `interaction` | 100 | The same control plus an exact state before one permitted read-only button click and a different answer afterward |

Populate the two new arrays with one task per distinct public site.
A scripted task has the following shape. This reserved example and the
digest marker are intentionally rejected. The synthetic tests demonstrate
complete records without publishing any candidate inputs.

```json
{
  "site": "example.org",
  "url": "https://travel.example.org/timetable",
  "language": "fr",
  "group": "travel",
  "target_id": "departure",
  "after": "Départ pour Lyon",
  "documents": 1,
  "subrequests": 2,
  "review_sha256": "<digest of the task review notes>"
}
```

### Selecting the answer

Each scripted or interaction task needs exactly one of `target_id` or
`target_css`. An existing ID task keeps its original registration digest.
For a page without stable IDs, replace the `target_id` field with a
class-based path such as `"target_css": "div.quote:nth-child(4) small.author"`.
This selects the author inside a quote that is its parent's fourth
element child. All element siblings count, including those without
the `quote` class.

- Use one to four steps within 256 characters. Each step contains
  one to three distinct classes and may start with a lowercase element
  name. Class names start with an ASCII letter and use up to 64 ASCII
  letters, digits, hyphens or underscores. Element names start with
  a lowercase letter and use up to 32 lowercase letters, digits or hyphens.
- Separate descendants with a single space. For a direct child, use
  one space on each side of `>`. A step can end in `:first-child` or
  `:nth-child(N)` with a decimal integer from 1 to 100 and no leading
  zeros. For example, `.panel:first-child > .departure.time` selects
  a child with both classes in a panel that is itself a first child.
- Both adapters scope class paths to the document body, exclude title
  elements and stay outside shadow trees. Omit the body prefix. The
  grammar excludes selector lists, attribute tests and other pseudo-classes.
- The final target must resolve to exactly one element with the expected
  text. A duplicate earns no credit even if the first answer is correct.
  Request counts, static controls and answer checks apply equally to
  both target types. Changing the reviewed path changes the registration.

### Interactions

An interaction task also has `"button": "Afficher les horaires"` and
`"before": "Choisir une destination"`. Use `null` if the target must be
absent before the click. Use a stable answer target, a unique accessible
button name and an approved operation that stays within the document.
The [button collector](COLLECT_ROSTER.md#one-reviewed-button) requires a
direct document, an explicit `type="button"` and no requests after the
click. It records multi-document interaction tasks as partial.
Pin expected document GETs including redirects (1–3) and script GETs
(0–8), excluding the mandatory robots check. Never submit data or use
credentials, private content or sensitive values.

Reviewers should record the owner domain in `site`, the task rationale,
permission and expected state in a separate review per task. Review the
distribution by group and language in `pins.json` before collecting.
The validator rejects overlapping declared domains, repeated hosts,
copied task definitions, duplicate review hashes and common placeholders.
It cannot resolve ownership across aliases, establish representativeness,
authenticate evidence or verify review time. Keep the registration hash in
an independent dated record. Never replace an unavailable site after
registration.

## First-attempt evidence

Use the same registered build and policy for all three cohorts. Preserve
the original anonymous HTTPS, same-origin, robots, pacing and isolation
rules, including an 80-second task deadline and at most four simultaneous
workers. Use a bounded queue and keep a single active task per origin.
Writes to a report should survive interruptions. Keep retries separate.
The existing 100-read reports omit reference observations and cannot be
submitted as new measurements.

A collector can create each report using the registration output.

```python
name = "scripted"
header = {k: pins[k] for k in ("registration", "run_id", "revision", "engines", "script_policy")}
report = dict(header, format="dashdom-public-cohort-v1", attempt=1,
              cohort=name, cohort_sha256=pins["cohorts"][name], cases=[])
report["cases"].append({
    "id": host,
    "task_sha256": pins["tasks"][name][host],
    "observations": observations,
})
```

Each observation is keyed by `dashdom`, `chrome`, `edge` or `firefox`.
Report a failure as a single field such as `{"result": "denied"}`.
Other failure codes are `unavailable`, `timeout`, `failed`, `partial` and
`miss`. An observation of a completed script-only read looks like this.

```python
observed = dict(result="observed", http=200, documents=1, subrequests=2,
                clicks=0, static_match=False, initialized=True, settled=True,
                script_issues=0, matches=1, answer_sha256=roster.text_digest(actual_text))
```

Supply actual counts and the observed answer. `text_digest` collapses
whitespace before hashing UTF-8. For legacy reads, use the observed
case-folded matching fragment within the first 100 results and record
whether it was present in the original response. For interactions,
record `clicks=1`, `before_matches` and `before_sha256`. An absent initial
target requires zero matches and a null digest. Keep all raw page content
and activity records private.

## Score

```sh
python -B benchmarks/compat/roster.py score ../dashdom-study/plan.json "$REGISTRATION" \
  ../dashdom-study/legacy.json ../dashdom-study/scripted.json ../dashdom-study/interaction.json --require-90
```

Use the independently stored `registration` value. Every score keeps 300
slots. A pass requires correct state, answer and request counts with all
three matching references. Missing reports or observations stay visible.
Unavailability, partial reads and reference disagreements earn zero credit.
The optional gate requires a recorded outcome for each engine on every
task and at least 270 shared passes. Omit the gate to inspect partial
progress. Invalid registrations, repeated cases, inconsistent identities
or repeated cohorts always fail. These checks quantify the submitted
sample. A broader compatibility claim still needs independent review of
the sample and collection.
