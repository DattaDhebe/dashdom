# Collect first-attempt public read evidence

[collect_roster.py](collect_roster.py) uses the existing [registration and
scoring protocol](ROSTER.md). It covers the 100 frozen `legacy` reads and,
when reviewed, the 100 `scripted` reads. It never operates controls or
collects the interaction cohort. Even perfect agreement on both read
cohorts would leave the 300-task study incomplete.

## Check the plan offline

Use Python 3.11 or later. First register the entire study, including the
reviewed definitions for the other 200 tasks, and independently preserve
the resulting `registration` digest. A starter plan cannot collect evidence.
Keep all study files in a private directory outside the checkout.

```sh
python -B benchmarks/compat/test_collect_roster.py
python -B benchmarks/compat/collect_roster.py ../dashdom-study/plan.json "$REGISTRATION"
```

The default command validates inputs without loading Playwright, launching
workers or making requests. Add `--output ../dashdom-study/legacy.json` to
check an existing report offline. Include `--cohort scripted` when checking
the second report.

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
collect_reads() {
    python -B benchmarks/compat/collect_roster.py "$study/plan.json" "$REGISTRATION" \
      --live --dashdom "$DASHDOM" --chrome "$CHROME" --edge "$EDGE" --firefox "$FIREFOX" "$@"
}
collect_reads --output "$study/legacy.json" --limit 4
collect_reads --output "$study/legacy.json" --resume --limit 396
collect_reads --cohort scripted --output "$study/scripted.json" --limit 400
python -B benchmarks/compat/roster.py score "$study/plan.json" "$REGISTRATION" \
  "$study/legacy.json" "$study/scripted.json"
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
  matches. Scripted reads require one exact answer at the reviewed body ID.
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

A synthetic test run earns no public passes. A complete study still requires
reviewed interaction tasks and a separate approved collector for them.
