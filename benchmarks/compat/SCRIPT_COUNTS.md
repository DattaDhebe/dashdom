# Script counts on three public reads

The [v2.0.1 recovery study](../../docs/results/web-reads/988061b.json) recorded
65 eligible script candidates on Next.js, CERN and USGS. Each read stopped
before initialization with zero script requests. The counter stops at the first
excess candidate, so 65 means **at least 65**. These observations select the
three tasks for a separate [paired check](script_counts.py).

One confined Linux build reads the three sites in their original order at the
default of 64 script slots, then in the same order with `--max-scripts 256`.
Each site gets one attempt per setting. One worker runs at a time, with at
least 60 seconds between completing a site's first visit and starting its
second. Both settings use recovery and the [public read policy](README.md#public-reads-with-javascript).
Anonymous same-origin HTTPS requests follow robots rules, at least two seconds
of spacing, zero link depth, three document requests including redirects,
eight script subrequests, 300 ms of quiet and an 80-second worker deadline.

See the [paired results](../../docs/results/v2.1.0/#three-public-pages) and
[local boundary checks](../../docs/results/v2.1.0/#script-limits-and-module-recovery).
The local checks use identical inputs and require no public network access.

## Verify offline

```sh
python -B benchmarks/compat/script_counts.py
python -B benchmarks/compat/test_script_counts.py
```

The plan pins the original tasks, selection report, ordered commands, timing
and script limits. Its SHA-256 is
`3a162d9cf6ab44339740d35c880611595f6515196d1e45be0d5429770814b3e5`.

## Repeat the local checks

Use Python 3.11 or newer. Set the two executable paths to the verified
Windows downloads. The fixture server binds only to loopback. Omit any
reference browser flags for a DashDOM-only run. The archived check uses
all five references, including the Playwright Firefox and WebKit builds.

```sh
python -B benchmarks/compat/script_limits.py --baseline --dashdom OLD_EXE --output before.json
python -B benchmarks/compat/script_limits.py --dashdom NEW_EXE --output after.json
python -B scripts/check_script_limits.py --zips OLD_ZIP NEW_ZIP
```

For the reference runs, install Playwright and add
`--chrome CHROME_EXE --edge EDGE_EXE --brave BRAVE_EXE --browser firefox --browser webkit`
to **both** fixture commands. The third command checks the committed results
against the two original archives. The fixture commands require fresh output
paths and do not edit the committed reports.

## Collect and interpret

To authorize the [workflow](../../.github/workflows/compatibility.yml) to
contact the sites, push a head commit containing `[script-counts]` to
`codex/crawl-script-budget-2-1-0` in `DattaDhebe/dashdom`. Leave both
100-site markers out. Manual dispatch, workflow reruns and merges to main
cannot start this check. Keep the first attempt, including failures.

The `public-script-counts` artifact contains `public-script-counts.json`.
Check `valid`, the commit and run IDs, binary digest and six ordered cases.
Preserve incomplete reports for diagnosis. Read the two summaries separately.
A partial match found the phrase despite a script issue. A candidate count
flagged `candidate_lower_bound` means the scan ended at 65 or 257. Each
visit gets a fresh response, so page changes and visit order can affect the
comparison. The HTML control belongs to that visit only. This targeted sample
has `public_corpus_credit: 0` and leaves the 100-site and 300-workflow scores
unchanged.
