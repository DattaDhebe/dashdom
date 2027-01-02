# Collect first-attempt website workflow evidence

[collect_roster.py](collect_roster.py) uses the existing [registration and
scoring protocol](ROSTER.md). The default cohort contains 100 frozen
`legacy` reads. Two more cohorts each require 100 reviewed tasks. A
`scripted` task reads a value produced by JavaScript. An `interaction`
task checks the change caused by one approved button click. Neither
of the read cohorts operates controls.

## Try one scripted task before registering the study

Before any approved visit, a collector operator can check the four
trusted executables and their normal isolation settings with **no study
task**. Run as an unprivileged Linux user. The command checks hashes and
versions before and after worker startup. It supplies no URL, does no
robots check and refuses a task, output file or live run flag. Keep its
output private. A successful host check supplies no permission or study
credit and does not validate the separate three-engine pilot transport.

```sh
python -B benchmarks/compat/preflight_scripted.py --check-host \
  --dashdom "$DASHDOM" --chrome "$CHROME" --edge "$EDGE" --firefox "$FIREFOX"
```

The [single-task preflight](preflight_scripted.py) uses the same
collector and controls on one candidate page. It accepts the
[scripted task fields](ROSTER.md) without a review digest. It rejects
clicks, requests for multiple documents and arbitrary CSS. The example
uses a [practice page](practice/quotes.json) from the public read tests.
The question asks for the first author in a list inserted by JavaScript.

The declared document and secondary GET counts are limits from the
start of each attempt. With `subrequests: 0`, only the robots check
and the document may reach the site. The native crawl uses the task
limits. Both the reference browser and its broker reject extra requests
before forwarding them. A pass also requires the observed counts to
match exactly. The frozen legacy plan keeps its original ceilings.

By default the tool validates the task and prints only its digest.
Use Python 3.11 or later. For a live run, follow the Linux setup below
and supply the four trusted executables and a new private output path.

```sh
task=benchmarks/compat/practice/quotes.json
python -B benchmarks/compat/preflight_scripted.py "$task"
python -B benchmarks/compat/preflight_scripted.py "$task" --live \
  --revision "$(git rev-parse HEAD)" --output "$study/probe.json" \
  --dashdom "$DASHDOM" --chrome "$CHROME" --edge "$EDGE" --firefox "$FIREFOX"
python -B benchmarks/compat/preflight_scripted.py "$task" --check "$study/probe.json"
```

All four workers must start with the expected versions and isolation
before the first site request. Each gets a single attempt with at least
60 seconds between browsers. Each engine compares the original document
and the settled result from its own response. Responses can vary between
browsers. A completed result contains build hashes, times, counts,
fixed outcomes and normalized answer digests. No page content or review
notes enter the report. If a process stops mid-attempt, keep its partial
report. The tool refuses to overwrite or resume it.

A successful check means the task is ready for human review. It adds
zero passes to the registered study. The [optional workflow](../../.github/workflows/scripted-preflight.yml)
runs only the fixed practice task and prints the verified observations.

## Check the plan offline

Use Python 3.11 or later. First register the entire study, including the
reviewed definitions for the other 200 tasks, and independently preserve
the resulting `registration` digest. A starter plan cannot collect evidence.
Keep all study files in a private directory outside the checkout.

```sh
python -B benchmarks/compat/test_collect_roster.py
python -B benchmarks/compat/test_roster_reference_action.py
python -B benchmarks/compat/collect_roster.py ../dashdom-study/plan.json "$REGISTRATION"
```

The default command validates inputs without loading Playwright, launching
workers or making requests. Add `--output ../dashdom-study/legacy.json` to
check an existing report offline. Include `--cohort scripted` when checking
the second report or `--cohort interaction` for the third.

## Check scripted request limits offline

These three cases cover a script with no allowance, one allowed script,
and a second script beyond the allowance. The native test records every
method and path on loopback. The optional Playwright tests fulfill the
page in memory and check which requests reach the simulated broker.
Add `--executable PATH` to select an installed browser by path.

```sh
python -B benchmarks/compat/test_scripted_budget.py --dashdom target/release/dashdom
python -B benchmarks/compat/test_scripted_budget.py --engine chrome
python -B benchmarks/compat/test_scripted_budget.py --engine edge
python -B benchmarks/compat/test_scripted_budget.py --engine firefox
```

## Check one button without contacting a public site

Build the source branch and use the loopback fixtures. The optional
reference tests require Playwright and installed browsers. Pass
`--executable PATH` to select a specific browser executable.

```sh
cargo build --locked
python -B benchmarks/compat/test_button_observation.py --dashdom target/debug/dashdom
python -B benchmarks/compat/test_reference_button_browsers.py --engine chrome
python -B benchmarks/compat/test_reference_button_browsers.py --engine edge
python -B benchmarks/compat/test_reference_button_browsers.py --engine firefox
```

The native test records every HTTP method and path on fresh local servers.
The reference tests fulfill the main request in memory and mock the broker
acknowledgment. Separate protocol tests check the worker and broker handshake.
These tests do not establish Linux isolation or website compatibility.

## Run only with permission

Use an unprivileged, disposable Linux host with no secrets. Require the
[DashDOM Linux sandbox](../../integrations/isolation/linux_sandbox.py),
`/usr/bin/unshare` with unprivileged user, mount, PID and network namespaces,
and a Python environment with Playwright available in isolated mode
(`python -I`). Use sandbox-capable Chrome and Edge executables and the
Playwright-compatible Firefox executable. Supply absolute paths to actual
binaries. Disable automatic updates for this study or use immutable copies.
Preserve the tested revision, build process, Playwright version, collection
times and review records separately. The report binds the registered source
revision and engine hashes. A hash alone cannot attest to a build's source
or the timing of an independent review.

The following example contacts public sites. All four executables must match
their registered hashes and versions, and all isolated launches must pass
preflight before the first request. The collector checks file identity
before and after each attempt and stops on changes.

```sh
study=../dashdom-study
collect_cohort() {
    python -B benchmarks/compat/collect_roster.py "$study/plan.json" "$REGISTRATION" \
      --live --dashdom "$DASHDOM" --chrome "$CHROME" --edge "$EDGE" --firefox "$FIREFOX" "$@"
}
collect_cohort --output "$study/legacy.json" --limit 4
collect_cohort --output "$study/legacy.json" --resume --limit 396
collect_cohort --cohort scripted --output "$study/scripted.json" --limit 400
# Only after the independent review permits each specific action.
collect_cohort --cohort interaction --output "$study/interaction.json" --limit 400
python -B benchmarks/compat/roster.py score "$study/plan.json" "$REGISTRATION" \
  "$study/legacy.json" "$study/scripted.json" "$study/interaction.json" --require-90
```

Each limit counts **new engine attempts**. One worker runs at a time in
registration order across all sites for DashDOM, then Chrome, Edge and
Firefox. The default starts with four DashDOM attempts. Use one private
output per cohort and one writer. The collector locks the directory and
flushes an atomic checkpoint before each launch. An interrupted attempt
remains a failure, even if the request never reached a site. Resume uses
the next unattempted engine and task. It rejects holes, reordered cases,
invalid observations and changes to pinned inputs. Never discard a report,
start another copy or combine retries with the first attempt. Keep the
original checkpoint and a dated independent record. The format cannot
detect deliberate history replacement.

## One reviewed button

1. Require a direct response and the exact registered number of anonymous
   same-origin script, Fetch or XHR GETs before clicking (zero through
   eight). A task pinned to more than one document gets a partial result
   without a visit. Compare the static and initialized reads from the
   same response. The final answer must be absent from the static control.
2. Wait for at least 300 ms of DOM and network quiet. The registered ID or
   class selector under the body must match exactly one element with the reviewed starting text, or
   no element when `before` is null. Empty text and absence are distinct.
3. Close the request gate. The reference worker also requires a receipt
   from its network broker. Resolve a unique enabled HTML
   `<button type="button">` by exact accessible name in the main document.
   Exclude links, forms, submit overrides, popover targets and commands.
   DashDOM uses its markup visibility rules. The reference browsers also
   check layout visibility. A changed revision or replaced node fails.
4. Dispatch once without focusing or retrying. Wait for another quiet
   interval and read the same target again. Extra clicks, navigation,
   popups, policy failures and attempted post-click requests invalidate
   the observation. A local DOM click does not test pointer input.
5. Save counts and normalized answer digests only. The scorer checks
   both states, the static control and all four engines. The quiet window
   bounds the observation. It cannot rule out changes after teardown.

This mode is for reviewed local-state controls such as revealing a
timetable. It cannot establish that an arbitrary button is safe. Never
use it for submission, authentication, purchases or changes to user data.

## What the observations mean

* Each attempt has 80 seconds. DashDOM uses the existing confined strict
  [live worker](live_workflows.py), restricted to the exact registered HTTPS
  origin. Robots checks, anonymous GETs, zero link depth, up to three
  document requests including same-origin redirects, up to eight script
  subrequests and at least two seconds of pacing apply. The separate engines
  leave at least 60 seconds before revisiting a site, including on resume.
* Each reference browser runs in a fresh network namespace without an
  external route. The broker checks all DNS answers and pins one public
  address with TLS hostname verification. It checks `robots.txt` before the
  document and applies its rules and delay to every allowed path. Only
  missing or gone robots files (404 or 410) permit a read without rules.
  Each reference independently requests one HTML document, then fulfills
  the static and scripted contexts from the same bytes. It permits at most
  eight same-origin GETs for scripts, Fetch or XHR. Browser request headers,
  cookies and bodies never reach the site. Third-party resources, downloads,
  service workers, stylesheets and images are outside the read model.
* The broker rejects redirects, encoded responses, ambiguous enforcement
  headers, robots files over 512 KiB and responses over 2 MiB. A task
  requiring multiple document requests cannot receive shared credit with
  this reference transport. Sites can serve different content across
  attempts and user agents. These measurements compare task outcomes under
  constrained transport.
* The references require a 300 ms interval without DOM mutations or
  outstanding page requests after load. Page exceptions and unsupported
  navigation prevent credit. Reads use the existing markup-based text
  projection. CSS layout and visual rendering are outside the assertion.
  Legacy reads compare a normalized case-folded fragment in up to 100
  matches. Scripted reads require one exact answer at the reviewed ID or class target under the body.
  The scorer checks the static control and exact request counts. A full
  static result buffer or a scripted answer reaching the native
  1,000-character text limit is conservatively incomplete.
* The report keeps registered task identities, build pins, result categories,
  bounded counters and digests of matched public answers. It excludes raw
  content, unmatched values, request logs, private headers and worker
  diagnostics. Websites can execute code and initiate permitted same-origin
  GETs. Review operator permission and read-only semantics before use. The
  network namespace complements the browser sandbox and does not provide
  filesystem isolation. Keep the host disposable and review all outputs.

A synthetic test run earns no public passes. The complete study still
needs 200 reviewed definitions and fresh first attempts on all 300 tasks.
