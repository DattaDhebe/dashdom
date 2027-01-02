# Does the answer require JavaScript?

**Planning record, 1 January 2027.** The [ten candidate questions](../../../../benchmarks/compat/pilot/candidates-v2.json)
are unverified hypotheses. The [30 slots](v2/raw.jsonl) have status
`untested`, ten for each engine. No pilot visits, matches, failures or
speed ratios are claimed. See the [derived counts](v2/report.json).
The separate [Linux smoke](../protocol-three/) runs one local scripted
fixture and the [train page](../train/windows-x64.json) is project-owned.

The [source review](REVIEW.md) flags conflicts with three hypotheses and
offers three possible replacements. Two produced the predicted changes
in all three [offline workers](../pilot-control/#two-candidate-documents).
No deployment, site permission or live request count has been confirmed.

## Questions to review

Each row asks for the text of one element after a direct, anonymous
document load. The plan records an exact target, answer and proposed GET
counts before any scored attempt. Treat every value as provisional until
its review and same-response control pass. Scope excludes sign-in,
data entry, clicks and all other interaction.

| # | Public target | Proposed check |
| --- | --- | --- |
| 1 | [toscrape.com](https://quotes.toscrape.com/js/page/2/) | `div.quote:nth-child(4) small.author` → Marilyn Monroe |
| 2 | [playwright.dev](https://demo.playwright.dev/todomvc/) | `header.header` → todos |
| 3 | [orangehrmlive.com](https://opensource-demo.orangehrmlive.com/web/index.php/auth/login) | `h5.orangehrm-login-title` → Login |
| 4 | [selenium.dev](https://www.selenium.dev/selenium/web/simpleTest.html) | `#withDocumentWrite` → with document.write and with document.write again |
| 5 | [saucedemo.com](https://www.saucedemo.com/) | `div.login_logo` → Swag Labs |
| 6 | [scrapingcourse.com](https://www.scrapingcourse.com/javascript-rendering/) | `.product-item:first-child .product-name` → Chaz Kangeroo Hoodie |
| 7 | [demoqa.com](https://demoqa.com/) | `.category-cards .card:first-child .card-body` → Elements |
| 8 | [globalsqa.com](https://www.globalsqa.com/angularJs-protractor/BankingProject/) | `strong.mainHeading` → XYZ Bank |
| 9 | [demoblaze.com](https://www.demoblaze.com/) | `.col-lg-4:first-child .card-title` → Samsung galaxy s6 |
| 10 | [realworld.io](https://angular.realworld.io/) | `.banner .logo-font` → conduit |

The sample targets educational demo pages and practice sites. It cannot
represent all websites. Review whether the page is still operated for
this purpose and allows this use. Never follow a redirected domain or
collect credentials. If the answer already exists in static markup, an
expected GET count is wrong or consent is missing, the task cannot
qualify. Keep that record and any future revised plan separate. The
[Playwright example](https://github.com/microsoft/playwright.dev/blob/main/mcp/introduction.mdx)
illustrates a candidate page. A published example alone does not establish
permission for repeated measurements.

## A correction before registration

The [first plan](../../../../benchmarks/compat/pilot/candidates.json) expected
one secondary GET on React TodoMVC. The [distribution HTML](https://github.com/tastejs/todomvc/blob/ff43b02e59dfa604386bb382034b2cd07c2bcd8a/examples/react/dist/index.html)
references two scripts. Its [base script](https://github.com/tastejs/todomvc/blob/ff43b02e59dfa604386bb382034b2cd07c2bcd8a/examples/react/dist/base.js)
also requests site data and can load cross-origin analytics. This does
not fit the proposed request budget and same-origin rules. The original
[schedule](raw.jsonl) and [report](report.json) are retained. No first
attempts or site scores existed. The old plan can only replay unscored.

The second plan changes question 4 only. Selenium's [source](https://github.com/SeleniumHQ/selenium/blob/571fe1bdf0eccbfd2100107f70c94f4e44d7d282/common/src/web/simpleTest.html)
and [Pages branch](https://github.com/SeleniumHQ/selenium/blob/gh-pages/web/simpleTest.html)
shared Git blob `399a00996d71c64fd798ecb2de92cb712ad0ea98`. The selected
element initially contains a script. Two inline writes produce its visible
text. On the [local source check](v2/source.json), Windows v2.1.1 and
Chrome 159 both returned one empty value without scripts and the proposed
answer with scripts. The test used identical source bytes and excluded
the image. The source file includes a form. No controls were activated.
[Lightpanda MCP 1.0.11](../pilot-control/selenium.jsonl) also returned
the expected before and after values in a separate Debian guest with only
loopback. These separate hosts establish no timing comparison. The live
task remains unverified.

The [OrangeHRM component](https://github.com/orangehrm/orangehrm/blob/230e9cfbe33c45a81e0186d5077709171cea2c7e/src/client/src/orangehrmAuthenticationPlugin/pages/Login.vue)
supports the proposed selector in question 3 but uses a translation
key. Verify the language and the actual rendered answer in the approved
rehearsal. A repository revision cannot establish deployment or permission.

To reproduce the source check, use an existing checkout of the cited
Selenium revision, a published DashDOM v2.1.1 executable, Python Playwright
1.66.1 and Chrome. Supply the unchanged HTML bytes without newline
conversion. The [checker](../../../../benchmarks/compat/pilot_source.py)
requires the reviewed file digest before launching either browser.

```sh
python -B benchmarks/compat/pilot_source.py --check docs/results/launch/pilot/v2/source.json
python -B benchmarks/compat/pilot_source.py --source "$SELENIUM/common/src/web/simpleTest.html" --dashdom "$DASHDOM" --chrome "$CHROME" --out source-new.json
```

## Worked preflight

The earlier [practice page](../../scripted-preflight/) has a separate URL.
The first run returned the expected author in DashDOM and failed in three
reference workers. After a broker fix, the same four builds all returned
Albert Einstein and the author was absent at the target before scripts.
Both saved runs replay with **zero study credit**. They do not qualify
the page-two question in the pilot.

```sh
python -B benchmarks/compat/launch_pilot.py --practice
python -B benchmarks/compat/launch_pilot.py --check docs/results/launch/pilot
python -B benchmarks/compat/launch_pilot.py --check docs/results/launch/pilot/v2
python -B benchmarks/compat/test_launch_pilot.py
python -B benchmarks/compat/test_pilot_journal.py
python -B benchmarks/compat/launch_pilot.py --drafts ../pilot-drafts
python -B benchmarks/compat/preflight_scripted.py ../pilot-drafts/01.json
```

## Before collection

1. Independently review ownership, permissions, traffic limits and the
   proposed question for each domain. Fill in the [review fields](../../../../benchmarks/compat/REVIEW_TASKS.md).
   Keep private notes and page content out of commits. Do not execute
   scripts from unreviewed sites on the host.
2. On an approved networked Linux x64 collector with the four isolated
   reference workers, follow the [rehearsal procedure](../../../../benchmarks/compat/COLLECT_ROSTER.md#try-one-scripted-task-before-registering-the-study).
   Create a new rehearsal record per approved question. Pin the initial
   reviewed HTML, GET counts, answer and script dependency. An earlier
   failed rehearsal must survive any repeat.
3. Require the source target to omit the answer and exactly one final
   target to match after 300 ms of quiet, with no script issues, action
   or network policy failures. Save the sealed review and a digest of a
   host record covering hardware, operating system, engine binaries,
   protocols and limits. Supply a short description of hardware, VM and
   resource limits in `HOST_DESCRIPTION`. Use the pinned executable paths
   from the [Linux comparison](../protocol-three/). Run the probe as an
   unprivileged user. Keep the generated `host.json` and the registration
   together and retain a separate dated copy of both. The draft is an
   example of the fields only.

```sh
python -B benchmarks/compat/review_tasks.py record ../pilot-reviews ../pilot-drafts/01-review.json
# After all ten approved preflights, in a fresh study directory
mkdir -m 700 ../pilot-run
python -B benchmarks/compat/pilot_journal.py ../pilot-run --probe-host "$HOST_DESCRIPTION" --dashdom "$DASHDOM" --lightpanda "$LIGHTPANDA" --chromium "$CHROME"
python -B benchmarks/compat/launch_pilot.py --register ../pilot-run/registration.json --reviews ../pilot-reviews --rehearsals ../pilot-rehearsals --host-record ../pilot-run/host.json
```

In the loopback-only [offline probe](../pilot-control/offline-host.json),
all three binaries matched the registered version pins. Substituting the
Chromium binary for Lightpanda failed before writing a host record. This
file describes the guest and must never be reused to register a live run.

## First attempts and remaining dependencies

The [validator](../../../../benchmarks/compat/launch_pilot.py) binds the three
Linux binaries to the [same-host smoke](../protocol-three/report.json).
Collect one attempt per slot, engine first, on the registered host. Use
the [study limits](../../../../benchmarks/compat/ROSTER.md#first-attempt-evidence),
concurrency one, a fresh worker, an 80-second deadline, robots checks,
anonymous same-origin HTTPS GETs, no redirects, at least two seconds
between requests and at least 60 seconds before reusing an origin.
Each engine must run both modes on the same response. Retain an
interruption or a denied request, never silently rerun it.

### Recording a first attempt

The [offline journal](../../../../benchmarks/compat/pilot_journal.py)
coordinates a single collector. It never contacts a website. Use one
private directory on a local Linux filesystem with hard links. Keep the
same directory after a crash. Before scheduling each worker, check the
site authorization separately and run the following from the collector.

```sh
python -B benchmarks/compat/pilot_journal.py ../pilot-run --status
python -B benchmarks/compat/pilot_journal.py ../pilot-run --begin --reviews ../pilot-reviews --rehearsals ../pilot-rehearsals --dashdom "$DASHDOM" --lightpanda "$LIGHTPANDA" --chromium "$CHROME"
```

A successful `--begin` flushes the slot's start record to disk and returns
a single-use `ticket`, the engine and the case number. Only dispatch
after that command succeeds. The journal rechecks the sealed reviews,
preflights, actual executable hashes, versions, system details, prior
results and timing. This detects a different configuration. It cannot
prove the identity of a machine or the bytes a worker observed.
The isolated collector must use the checked executables, enforce the
request rules and stop the worker within the deadline.

Registration records the UTC finish of each site's final rehearsal as
`rehearsal_finished` alongside its digest. The rehearsal must finish
before or at registration. The first start on that site must be at least
60 seconds later than that finish, even after restarting the journal.
A start just before the boundary leaves the slot unused. The same check
applies to replayed results. Successful rehearsals must fit the 80-second
deadline and allow at least two seconds for each document and secondary
GET plus 300 ms of quiet. Denials can be immediate. Keep failed reports.

Immediately finish the slot from that collector with a private JSON
object containing exactly `ticket`, an `observation` in the
[roster schema](../../../../benchmarks/compat/ROSTER.md#first-attempt-evidence),
`inputs` and `metrics`. Never include response text or URLs.

* Use `null` for missing measurements. Keep the observation, including
  a refusal, timeout or interruption. An otherwise correct answer without
  worker evidence is recorded as `missing_worker_evidence`. Do not fill
  gaps with other runs.
* A complete measurement contains a Boolean `clean` shutdown flag,
  `wall_ns` from before process creation through the answer,
  `peak_tree_rss_bytes` and `memory_samples` from 5 ms process tree
  sampling, `response_bytes` for the task replies, `mcp_calls` (null for
  CDP), `calls`, `startup_ns`, `handshake_bytes` and `quiet_ns`.
  Keep the [loopback procedure](../protocol-three/) boundaries. Measure
  startup through initialization and count its response bytes separately.
  Record only the scripted task commands in order. DashDOM calls
  `dashdom_navigate` then `dashdom_extract`. Lightpanda calls `goto` then
  `evaluate`. Chromium calls `Page.navigate` then `Runtime.evaluate`.
  An incomplete sequence or missing initialization cannot earn a pass.
* Measure `quiet_ns` from the last resource activity to the answer.
  A late request resets it to zero. Require 300 ms after initialization,
  within the measured wall time. A shorter interval is an `unsettled`
  miss even with the right answer and a reported settled state. The
  [offline worker](../pilot-control/#measuring-the-worker-separately)
  retains these fields for replay without using a study slot.
* Set `inputs.static_sha256` to the SHA-256 of the document used by the
  script-free control. Set `inputs.responses` to the ordered list of
  SHA-256 hashes of response bodies delivered to the scripted worker,
  document first, then each subrequest. Use `inputs: null` if unavailable.
  The scorer derives its own digest from that list. A missing trace,
  mismatched control or wrong body count cannot earn a correct answer.
* For each response include one entry in `inputs.gaps`. Start with
  `document` after robots.txt, then use `script`, `fetch` or `xhr` in
  delivery order. Retain only `kind`, `minimum_ns` and `waited_ns`.
  Measure from the preceding response's completion to the next request
  start using the collector's monotonic clock. Apply the stricter of
  two seconds and the site's rules before each GET. If timing is
  unavailable, set `gaps` to `null`. The attempt stays in the record.

For an offline example, reduce two timestamps using the same robots
parser as the reference collector. Run from `benchmarks/compat`.

```python
from launch_pilot import request_gap

rules = b"User-agent: *\nCrawl-delay: 2.5\n"
gap = request_gap("script", rules, "/task.js", 500_000_000, 3_000_000_000)
assert gap == {"kind": "script", "minimum_ns": 2_500_000_000, "waited_ns": 2_500_000_000}
```

The scorer keeps short or impossible waits as `request_pacing` misses
and withholds timings. The document wait must precede the scripted worker.
The first subrequest gap can include the static check and startup, but
the broker still has to sleep for the required delay after initialization.
That delay and every subsequent measured gap must fit before the final
quiet interval. For example, six serial scripts requiring two seconds
each need at least 12 seconds between startup and quiet. The scorer compares
resource kinds and required delays between engines. Actual waits can vary.
The approved collector still has to enforce site permission, isolation,
robots rules and request limits at runtime.

```sh
python -B benchmarks/compat/pilot_journal.py ../pilot-run --finish ../worker-reply.json
```

After an interruption, ensure the worker has stopped. Use `--status` to
retrieve the pending ticket. If the reply was lost, retain the slot with
`--interrupt "$TICKET"` instead of `--finish`. This records a failure,
or a timeout after 80 seconds. Subsequent starts require the previous
slot to be closed. No journal operation retries a request or overwrites
a slot. Both the status and export commands validate the ordered history.
Keep an independent private copy for review. Only export once all 30
slots have closed.

The report retains each miss and its reason. It withholds **all** timing
comparisons if any input varies across engines, any answer fails or any
sample is incomplete. With all gates satisfied it derives cold median and
p95, throughput, peak sampled memory, calls and bytes. The public plan
allows one cold attempt per task. Warm measurements stay in the local
suite to avoid repeat visits outside the review.

```sh
python -B benchmarks/compat/pilot_journal.py ../pilot-run --export
python -B benchmarks/compat/pilot_journal.py ../pilot-run --status
python -B benchmarks/compat/launch_pilot.py --summarize ../pilot-run
python -B benchmarks/compat/launch_pilot.py --check ../pilot-run
```

## Collector requirements

The rehearsal runner supports DashDOM, Chrome, Edge and Firefox.
Use the [host-only preflight](../../../../benchmarks/compat/COLLECT_ROSTER.md#try-one-scripted-task-before-registering-the-study)
to test a proposed collector without providing a URL. In the
[GitHub Linux check](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759704162),
Chrome and Edge were installed, but the runner refused the unprivileged
network namespace required by the rehearsal. No live tasks ran.
The separate network-disabled container passed eight local Lightpanda
controls. That container check cannot substitute for rehearsal isolation.
The Linux guest used for the local comparison has **no external route**.
The live pilot still needs task reviews, networked isolation and a verified
Lightpanda adapter for the same public network, static-control and quiet-window
rules. The [three-engine rehearsal](../pilot-control/#measuring-the-worker-separately)
validated separate processes, control and script hashes, a denied request,
script failures and metric boundaries on loopback. A [paced rehearsal](../pilot-control/#replaying-request-delays)
used the reference request policy with a fixed in-memory loader and
verified 15 measured waits. The [offline adapter](../pilot-control/)
classified eight local
controls correctly, including two failures the MCP console did not expose.
It requires loopback-only isolation and cannot broker public visits.
Until then, the scorer cannot establish live correctness or performance.
Neither a rehearsal nor these planned rows changes the [100-site audit](../../web-reads/)
or the separate 300-task protocol.

## Include a reviewed run in the dashboard

The [index](runs.json) is empty. Keep the study offline until an independent
reviewer and an approved collector are available. The original plan and
[v2 schedule](v2/) stay intact.

After completing an authorized run, validate the export in private.

```sh
python -B scripts/evidence_dashboard.py --pilot-entry ../pilot-run
```

The command checks all 30 first attempts and prints only the registration
digest and the SHA-256 of the exact raw file. It does not copy files.
The scorer rejects reused digests across evidence types, future timestamps
and sample counts that cannot fit the 5 ms interval. Independent review
is still needed to verify the contents of the private records. Each
engine's date is the UTC day it first ran.

After privacy review and approval for publication, put only `host.json`,
`registration.json`, `raw.jsonl` and `report.json` under
`runs/<registration_sha256>/` here. Keep private review notes, rehearsals
and the journal outside the repository. Append the printed object to
`runs.json`. Run the [dashboard checks](../../../EVIDENCE.md#add-a-recording).
Every indexed run is replayed. Missing files, duplicate registrations and
changed raw bytes stop regeneration.
