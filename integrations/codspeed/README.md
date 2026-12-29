# DashDOM benchmarks on CodSpeed

This directory is the complete source of a separate private benchmark
repository. Only its manual workflow uses a CodSpeed runner. The public
DashDOM repository stays on standard GitHub Actions runners.

## Connect the repository

1. Create a [GitHub Free organization](https://github.com/organizations/plan)
   and an empty private repository called `dashdom-benchmarks`. Keep access
   limited to trusted maintainers. Leave public runner access disabled.
2. From a DashDOM checkout, export just this directory to that empty
   repository. Replace `ORG` with the organization login. No DashDOM branch,
   release or repository needs to move.

   ```sh
   git subtree push --prefix=integrations/codspeed https://github.com/ORG/dashdom-benchmarks.git main
   ```

3. Sign in to [CodSpeed](https://app.codspeed.io/) and choose **Settings →
   Import**. Install the GitHub app for the organization, select only
   `dashdom-benchmarks` and enable it. Follow the [setup guide](https://codspeed.io/docs)
   and [Macro Runner requirements](https://codspeed.io/docs/integrations/ci/github-actions/macro-runners).
   Keep the [Hobby plan](https://codspeed.io/pricing) and check the available
   credits before dispatch. Even a probe consumes runner credits. No personal
   access token or stored CodSpeed token is needed.

## Check the machine first

Open **Actions → DashDOM on dedicated Linux → Run workflow** on the default
branch and select **probe**. The job checks the pinned checkout and runs the
existing hardware checks as an unprivileged user in a systemd scope. It
requires physical x86_64 Linux, a Ryzen 9950X, a working user manager and
cgroup v2 limits of two CPUs and 2 GiB. It stops before building or timing
anything. Inspect `probe.log`. A failed probe means this environment cannot
yet provide a qualified measurement.

## Run and verify the comparison

Confirm that the [runner](https://codspeed.io/docs/features/macro-runners)
is reserved exclusively for the full job. Save the provider's reservation
details and job URL. Only then select **compare-exclusive**. Each dispatch
can get a different machine, so the job repeats all checks. Concurrency is
one job and the timeout is 60 minutes. A push or pull request cannot trigger it.

The workflow builds [DashDOM v0.8.0](https://github.com/DattaDhebe/dashdom/tree/6d80b85a9e90c3e59b2d2db594bb6f2b72653a4d)
from its pinned Git commit, verifies Lightpanda 1.0.11 by SHA-256 and runs the
frozen paired benchmark once. A separate [CodSpeed CLI benchmark](codspeed.yml)
tracks the entire Python and DashDOM process on 15 local pages. Its time
includes harness overhead and cannot be used for browser speedup claims.

Download the run artifact within seven days. Keep the evidence digest in
the job summary separately with the reservation, machine settings and UTC
window. A failed comparison may still have complete evidence. Review
`replay.log` for both `verified` and `accepted`. Follow the
[offline verification steps](https://github.com/DattaDhebe/dashdom/blob/v0.8.0/docs/DEDICATED_LINUX.md#verify-a-saved-run-offline)
in the measured checkout with `--require-build` and the saved digest.

To test the dispatch logic locally from the DashDOM source repository,
run `python3 -B integrations/codspeed/test_benchmark.py -v`. It uses mock
hardware and consumes no runner credits.
