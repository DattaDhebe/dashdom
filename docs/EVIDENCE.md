# Reading the DashDOM evidence tables

Use [public reads](compatibility.html#evidence) for website tasks,
[Playwright](playwright.html#evidence) for API operations or
[history](history.html#evidence) for all recorded workloads. Filter by
workload, build, platform and date source. The **Raw** links download individual
records. **Rerun** opens the relevant procedure. The
[combined JSON](results/launch/dashboard.json) includes the individual
counts, source paths, build digests where available and comparison keys.

A *release* identifies a published DashDOM artifact. A *development* row
identifies a source build. Two workers can print the same version and
still contain different code. A *reference* identifies another engine
running a specific check.

## Which day does a row show?

The table displays the calendar day in the source. Dates from different
time zones can overlap. Use **Date source** to compare like records. The
download includes the same label as a `date_basis` code.

| Date source | JSON code | Evidence |
| --- | --- | --- |
| Run start (UTC) | `start_utc` | The recording includes a UTC start timestamp. A registered pilot uses the first start per engine. |
| Archive date (UTC) | `archive_utc` | The original Playwright record has no timestamp. This is the day the file entered the repository. |
| Study date | `study` | The study notes give a day without a time zone. |
| Study date (UTC+05:30) | `study_ist` | The [callback](results/launch/callbacks/), [window ID](results/launch/window-ids/) and [background read](results/launch/background-reads/) notes give the date in India Standard Time. |
| Plan date | `plan` | The proposed tasks have no attempts. |

Archive and study dates cannot establish when a particular task ran.

## Interpret a row

The sample size is the sum of correct, partial, failed, unavailable and
untested counts. Filters hide rows without changing those totals. Changes
compare the number correct against the previous comparable build with
the same workload, engine, platform and sample size. A dash means there is
no such comparison. A new script policy or wider diagnostics start a new
series. A change on a live site can also reflect new content or access
conditions.

- **100 public sites.** Each first attempt checks a specific phrase.
  A clean match counts as correct. A match with an exception or a blocked
  or failed script is partial. Access checks, request failures, HTTP
  errors and blocked cross-origin redirects count as unavailable.
  Timeouts, script failures, lost matches and wrong text count as failed.
  The [original site reports](results/web-reads/) retain the finer
  classifications, including whether the answer was already in HTML.
  The separate [300-task plan](../benchmarks/compat/ROSTER.md) needs
  independent evidence.
- **Eight URLs via MCP.** A selector and a Markdown check, each repeated
  four times per URL, give 64 observations. Five URLs belong to DashDOM.
  Both [release runs](results/mcp-reads/) use the original expected answers.
  Mismatches and script errors count as failed. See the
  [train regression](TRAIN_RESULT.md) for a controlled follow-up.
- **Local paired time.** The [Linux x64 run](results/launch/paired-linux/) compares
  v2.1.1 with Lightpanda 1.0.11 over two trials of 40 blocks each. Expand
  a row to see the ratio and its interval, MCP call count, response bytes
  and worker peak. Each engine's row contains 800 timed tasks. The same
  paired ratio is shown on both rows for a trial.
- **Scripted public pilot.** The [ten proposed tasks](results/launch/pilot/)
  await review and approval. Each engine has ten untested entries and no
  scored attempts. The plan date and binary pins identify the proposed
  study. They do not indicate a live run. The [pilot checker](../benchmarks/compat/launch_pilot.py)
  rejects a score without a corresponding registered attempt. Once a
  [reviewed run](results/launch/pilot/#include-a-reviewed-run-in-the-dashboard)
  is indexed, the date is the first UTC start for that engine. Expand the
  row for cold measurements or the reasons timing was withheld. Each run
  has its own identifier. No historical change is inferred between runs.
- **Playwright.** The [locked matrix](results/playwright/) checks
  117 operations with both Python and Node.js. The
  [open-root fixture](results/launch/playwright/) adds a separate set
  of 20 paired checks. Each pair requires two passes. A mismatch or
  client error in either client fails that operation. The tagged v2.1.1
  bridge and release ZIP passed four of the 20. Development ZIPs passed
  all 20. The Chrome, v2.1.1 and `86a9d63` locked matrices use UTC archive
  dates because their JSON omits timestamps. Dates for the additional cases refer to
  the fixture study.
- **Local replies.** The [import](results/launch/imports/),
  [callback](results/launch/callbacks/), [window ID](results/launch/window-ids/)
  and [background read](results/launch/background-reads/)
  builds each have two Windows x64 trials with 20 tasks in 40 paired
  blocks. Each baseline row names the build it was paired with. Each side has
  800 measured task executions. The table compares complete response
  bytes against the fixed baseline within each trial. A byte count alone
  cannot establish a change in tokens, cost or elapsed time.
- **Offline decision checks.** The [worker rehearsal](results/launch/pilot-control/#measuring-the-worker-separately)
  has a positive read and three deliberate exclusions per engine. Correct
  counts decisions, including recognizing the exclusions. Expand the
  controls to inspect the first generic failure and the subsequent
  typed diagnosis. Both runs are independent of public-site counts.
- **Paced offline checks.** The [broker rehearsal](results/launch/pilot-control/#replaying-request-delays)
  checks the same four decisions for each engine with a 2.5-second
  delay. Expand each row to inspect the document and script waits.
  Only one read per engine qualifies. The three other cases deliberately
  test exclusions, so the dashboard withholds performance comparisons.
- **Local scripted reads.** The [three-engine Linux VM recording](results/launch/protocol-three/)
  uses one scripted loopback fixture. Expand **Cold and warm** for sample
  sizes, median and nearest-rank p95 wall times, active reads per second,
  MCP calls, response bytes and peak process-tree RSS. Startup replies are
  separate. Cold time includes startup. RSS is sampled every 5 ms.
  The [earlier local pair](results/launch/protocol/) is listed separately.
  Chromium was unavailable for that initial run and supplied no observations.
  Each measured engine keeps its own sample. Timing is withheld for an
  incomplete or incorrect sample.

None of these workloads establishes overall website compatibility. Do not
add the denominators across workloads.

## Check the published tables offline

Use Python 3.11+ in a checkout. The default checks need no browser or
external service. They verify recorded identities and totals and compare
the regenerated pages and JSON with the checked-in files.

```sh
python -B scripts/evidence_dashboard.py --check
python -B scripts/test_evidence_dashboard.py
python -B scripts/check_read_dashboard.py
python -B integrations/cdp/matrix/render.py --check
```

With Python Playwright and a local Chrome executable, the following
commands also exercise the filters, keyboard controls, downloads and
narrow layouts on loopback.

```sh
python -B scripts/test_evidence_dashboard.py --chrome /path/to/chrome
python -B scripts/check_read_dashboard.py --chromium /path/to/chrome
```

## Add a recording

Preserve the original files. Review the workload definition, executable
identity, platform, date and complete set of attempts. Register any new
public run in the [read validator](../scripts/check_read_dashboard.py).
Then update the [dashboard generator](../scripts/evidence_dashboard.py).
Use an existing comparison series only when the test definition, policy
and scoring remain the same.

Run `python -B scripts/evidence_dashboard.py --write` and repeat the
checks. The [table template](../scripts/evidence_panel.html) and
[styles](../scripts/evidence_panel.css) supply all three pages.
The script also runs the [Playwright page renderer](../integrations/cdp/matrix/render.py).
It leaves the original study JSON, timing explorer and individual
operation filters intact.
