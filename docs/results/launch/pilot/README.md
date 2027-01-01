# Does the answer require JavaScript?

**Planning record, 1 January 2027.** The [ten candidate questions](../../../../benchmarks/compat/pilot/candidates.json)
are unverified hypotheses. The [30 slots](raw.jsonl) have status
`untested`, ten for each engine. No pilot visits, matches, failures or
speed ratios are claimed. See the [derived counts](report.json).
The separate [Linux smoke](../protocol-three/) runs one local scripted
fixture and the [train page](../train/windows-x64.json) is project-owned.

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
| 4 | [todomvc.com](https://todomvc.com/examples/react/dist/) | `.todoapp .header` → todos |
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
python -B benchmarks/compat/test_launch_pilot.py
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
   protocols and limits. Keep a separate dated copy of the registration.

```sh
python -B benchmarks/compat/review_tasks.py record ../pilot-reviews ../pilot-drafts/01-review.json
# After all ten approved preflights, in a fresh study directory
python -B benchmarks/compat/launch_pilot.py --register ../pilot-run/registration.json --reviews ../pilot-reviews --rehearsals ../pilot-rehearsals --host-record ../pilot-host.json
```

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

For a registered log, keep each schedule key and replace `status` and
`reason` with the registration digest, UTC `start`, UTC `finish` and an
`observation` in the [roster schema](../../../../benchmarks/compat/ROSTER.md#first-attempt-evidence).
Store the digest under `registration`. Score only in the new directory.

```sh
python -B benchmarks/compat/launch_pilot.py --summarize ../pilot-run
python -B benchmarks/compat/launch_pilot.py --check ../pilot-run
```

The rehearsal runner supports DashDOM, Chrome, Edge and Firefox.
The Linux guest used for the local comparison has **no external route**.
The live pilot still needs task reviews, networked isolation and a verified
Lightpanda adapter for the same network, static-control and quiet-window
rules. Its ordinary MCP evaluation does not prove those properties.
Until then, the scorer cannot establish live correctness or performance.
Neither a rehearsal nor these planned rows changes the [100-site audit](../../web-reads/)
or the separate 300-task protocol.
