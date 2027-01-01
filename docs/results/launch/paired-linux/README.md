# DashDOM v2.1.1 and Lightpanda 1.0.11 on Linux x64

**1 January 2027. Both engines answered 1,600/1,600 timed tasks correctly.**
Every warmup and parallel task also passed. All workers exited cleanly.
No timeout, retry, missing sample or incorrect answer was recorded.

[Results by task group](table.md) · [Machine-readable summary](report.json) ·
[First attempts](paired/raw.jsonl) · [Earlier smoke check](smoke/raw.jsonl)

## What was faster

On this 20-task loopback workload, DashDOM took **56.4% and 56.8% less
elapsed time** by median paired block ratio. Each block includes all
20 tasks. The two 95% bootstrap intervals for DashDOM time divided by
Lightpanda time were 0.4193–0.4404 and 0.4175–0.4427. The upper limits
were below 0.80. Each of the five task groups met the requirement that
DashDOM p95 stay within 105% of Lightpanda p95 in each trial.

Lightpanda used 800 MCP calls and returned 236,684 and 236,717 bytes in
the two trials. DashDOM used 1,800 calls and returned 1,899,178 and
1,900,468 bytes. The two adapters use different tools. See the [MCP
client](../../../../benchmarks/mcp_client.py) for the exact operations.
This comparison used default replies. [Compact replies](../verification/)
have their own comparison with an earlier DashDOM build.

## Scope

The guest ran Debian Linux 6.12.117 x86_64 with Python 3.13.5 on QEMU
WHPX, two virtual CPUs, 3 GiB of guest memory and a 2 GiB cgroup. The
host was shared. The guest had only loopback. The trial ran as UID 1000
with telemetry disabled. Each Lightpanda worker logged a warning about
the lack of certificates. All fixture requests used plain HTTP on
loopback. No external HTTPS sites were visited.

The source came from [48b2e65](https://github.com/DattaDhebe/dashdom/commit/48b2e6520eba4cff2086258fd8ef36a97d53e4e4).
The guest ran the [published Linux x64 executable](../../v2.1.1/packages.json).
It had neither Git history nor a Rust compiler. The raw header records
those fields as null and includes source, lockfile, harness and executable
digests. The two engines used MCP 2025-06-18. The harness checks answers
and request sequences against [the original workload](../../../../benchmarks/workload.py).
One worker per engine stays warm for a trial. Each trial runs a warmup,
then 40 blocks in balanced randomized order at concurrency one. Seeds
are 375923 and 887419. The bootstrap uses 10,000 resamples and the
trial seed plus one. Startup and the separate two-worker throughput
experiment do not enter the paired ratios.

Read the [protocol](../../../BENCHMARKS.md#linux-measurements-on-2026-12-27)
before repeating. The [three-engine smoke test](../protocol-three/)
measures cold reads and process-tree memory separately. The [public
pilot](../pilot/) remains unscored. These measurements are specific to
the tested builds, machine, adapters and loopback workload.

## Reproduce

From the review branch, replay the archived observations without a network.
The checker verifies both raw digests and reuses the original scoring code.
`--write` regenerates the summary and table from those same inputs.

```sh
python3 -B benchmarks/compat/launch_pair.py --check
python3 -B benchmarks/compat/test_launch_pair.py -v
python3 -B scripts/evidence_dashboard.py --check
```

For new measurements use a fresh checkout at the tagged source, the
[verified DashDOM archive](../installs/) and the [pinned Lightpanda
Linux binary](https://github.com/lightpanda-io/browser/releases/tag/1.0.11).
Run unprivileged with the same cgroup v2 limits. Use empty output paths
and keep the original measurement files even if a command fails.

```sh
export LIGHTPANDA_DISABLE_TELEMETRY=true
echo "d288ebb123374815073d494e9d25d8dc87d7cdc2bc98bc7003c9c3a4fc07a1f8  target/release/dashdom" | sha256sum -c -
echo "8734662871929c56651670a4ce382d5a08e8aa701db5cff333fff8296a1ec120  /usr/bin/lightpanda" | sha256sum -c -
python3 -B benchmarks/run.py smoke --dashdom target/release/dashdom --lightpanda /usr/bin/lightpanda --out results/smoke
python3 -B benchmarks/run.py compare --dashdom target/release/dashdom --lightpanda /usr/bin/lightpanda --out results/paired
python3 -B benchmarks/report.py results/paired
```
