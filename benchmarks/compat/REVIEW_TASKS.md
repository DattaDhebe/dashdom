# Review public workflow definitions offline

Use this optional helper to prepare a [public study plan](ROSTER.md)
one task at a time. It keeps the original 100 read definitions and
checks each new entry against the existing registration rules. It reads
local files only. A recorded review earns no website passes.

## Record a task

Use Python 3.11 or later. The examples assume a private workspace at
`../dashdom-study` with an empty subdirectory called `reviews`. Keep
drafts, plans, registration receipts and evidence outside that subdirectory.
Store JSON files as UTF-8 without a byte order mark.

```sh
python -B benchmarks/compat/review_tasks.py template scripted > ../dashdom-study/scripted-draft.json
python -B benchmarks/compat/review_tasks.py template interaction > ../dashdom-study/action-draft.json
```

For pages without a stable ID, choose a [class-based target](ROSTER.md#selecting-the-answer)
when creating the draft. Both cohorts accept `--target css`.

```sh
python -B benchmarks/compat/review_tasks.py template scripted --target css > ../dashdom-study/class-draft.json
```

Supply exactly one target. The default template uses `target_id`.
The class template uses `target_css`, for example
`.panel:first-child > .departure.time`. Review the exact path against
both states of the page. A selector returning multiple final elements
cannot pass. The review digest covers the original spelling. Reordering
classes or changing `:first-child` to `:nth-child(1)` does not create a
distinct task.

Fill in one draft after reviewing the page, its permitted use and its
expected behavior independently of the evaluated build. The `task` object
uses the [roster fields](ROSTER.md#before-collecting). The helper computes
`review_sha256` when it records the draft. Use a different approved public
site for each new task. An interaction needs one named button and either
an exact initial target text or `null` for an absent target.
For the [interaction collector](COLLECT_ROSTER.md#one-reviewed-button),
choose a single direct document and a standalone `type="button"` with
no form, command or popover attributes. Record all expected script and
data GETs before the click. The click must need no further requests.

| Review field | Evidence to record |
| --- | --- |
| `reviewed_on` | Date of review in YYYY-MM-DD format |
| `reviewer_ref` | Local code for the review record, without personal information |
| `purpose` | The real question this task answers and why the site belongs in the sample |
| `permission` | The basis for the approved read and any limits that apply |
| `control` | Evidence that the final answer is absent in the same HTML before scripts run and appears once after the required steps |
| `request_basis` | How the expected counts of document and script GETs were established |
| `action_scope` | For an interaction, why one click is read-only, stays in the document and produces the specified state change |

Use separate, single-line notes. Avoid names, credentials, source text
and private URLs. The helper checks the fields and consistency. The
reviewer remains responsible for permissions, ownership across domains,
the accuracy of observations and the sampling rationale.

```sh
python -B benchmarks/compat/review_tasks.py record ../dashdom-study/reviews ../dashdom-study/scripted-draft.json
python -B benchmarks/compat/review_tasks.py inspect ../dashdom-study/reviews
```

Record one draft at a time. Each accepted review creates a new JSON file
whose name is the SHA-256 of its exact bytes. The digest covers the
cohort, task and review notes. Keep the printed digest separately.
The helper never overwrites a file and rejects altered entries on the
next read. It checks up to 200 files, each limited to 32 KiB. To correct
a record, start a new review directory with the unchanged entries and
record a revised draft. Retain the earlier directory and receipt.

`inspect` reports missing and recorded tasks in both new cohorts with
counts by group and language. Use those distributions to review sampling
gaps. The report excludes the private notes and answers.

## Assemble and verify the registered plan

Generate a starter once. Fill in the run ID, revision, browser versions
and executable hashes as described in the [registration guide](ROSTER.md).
Leave both new task arrays empty in this identity file.

```sh
python -B benchmarks/compat/roster.py starter > ../dashdom-study/identity.json
```

After recording 100 scripted reads and 100 interactions, run these checks.

```sh
python -B benchmarks/compat/review_tasks.py assemble ../dashdom-study/reviews ../dashdom-study/identity.json ../dashdom-study/plan.json
python -B benchmarks/compat/roster.py register ../dashdom-study/plan.json > ../dashdom-study/pins.json
python -B benchmarks/compat/review_tasks.py verify ../dashdom-study/reviews ../dashdom-study/plan.json
```

Assembly orders each new cohort by reviewed site, runs the unchanged
registration validator and creates a new plan only if all checks pass.
Store its registration hash independently before collection. The same
hash must appear in the registration receipt and verification output.
Verification checks the exact tasks and note bindings. Compare the stored
hash again before using the plan, since anyone able to replace the whole
directory and plan could also produce a new registration.

Run `python -B benchmarks/compat/test_review_tasks.py` for the offline
tests. They use temporary synthetic records, with no study data retained.
