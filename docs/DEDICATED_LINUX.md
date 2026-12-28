# Dedicated Linux benchmark

Use [the launcher](../scripts/dedicated_linux.py) to compare DashDOM with
Lightpanda on an exclusively reserved physical x86_64 Linux machine. It runs
the existing [frozen workload and acceptance checks](BENCHMARKS.md#frozen-workload).
The launcher does not reserve a machine, install software or submit results.

## Preview anywhere

From the repository root with Python 3.11 or newer, inspect the exact commands
and exercise the launcher using mocked hardware. These steps need no browser
binaries or network connection and produce no performance measurements.

```sh
python3 -B scripts/dedicated_linux.py plan
python3 -B scripts/test_dedicated_linux.py -v
```

## Prepare the machine

Reserve the entire machine for the duration of both phases. Stop unrelated
workloads. Use an unprivileged account with a systemd user manager and cgroup
v2 CPU and memory controllers. Record the machine model, power settings and
reservation window alongside the results.

Build the revision under test and verify the pinned [Lightpanda 1.0.11
release](https://github.com/lightpanda-io/browser/releases/tag/1.0.11) before
making it executable. Run these commands in Bash in a fresh checkout.

```bash
set -euo pipefail
mkdir -p target
python3 -B benchmarks/test_bench.py -v
{
  git rev-parse HEAD
  rustc -Vv
  cargo build --locked --release
} 2>&1 | tee target/dedicated-build.log
curl -fL https://github.com/lightpanda-io/browser/releases/download/1.0.11/lightpanda-x86_64-linux -o target/lightpanda
echo '8734662871929c56651670a4ce382d5a08e8aa701db5cff333fff8296a1ec120  target/lightpanda' | sha256sum -c -
chmod +x target/lightpanda
```

## Check prerequisites and measure

Use the same limits for both commands. A successful `check` verifies local
prerequisites without starting either browser. The launcher rejects root,
missing or unlimited cgroup v2 settings, CPU hypervisor flags, detected VMs
and containers, and inconclusive
[systemd-detect-virt](https://www.freedesktop.org/software/systemd/man/latest/systemd-detect-virt.html)
results. Detection cannot prove exclusivity. Supply `--exclusive-host` only
when you have independently confirmed the reservation.

```bash
systemd-run --user --scope -p MemoryMax=2G -p CPUQuota=200% \
  python3 -B scripts/dedicated_linux.py check
systemd-run --user --scope -p MemoryMax=2G -p CPUQuota=200% \
  python3 -B scripts/dedicated_linux.py run --exclusive-host
```

If already inside a dedicated scope with these limits, invoke the Python
commands directly. The launcher repeats the checks in the measurement scope,
then runs paired smoke and comparison sequentially. A failed smoke stops
the run. The comparison exit status reflects the existing correctness and
performance gates. Keep failed runs. Use a fresh `--out` directory for each
new measurement.

## Inspect and retain evidence

Keep `target/dedicated-build.log` and the complete `target/dedicated-linux/`
directory. It contains `host.json` with the operator attestation, start time,
limits, executable hashes and commands, plus logs for each phase started.
The `smoke/` and `compare/` directories hold each phase's raw observations,
worker stderr and completed reports. After the comparison, the launcher writes
`evidence.json` with SHA-256 hashes of these files, both phase logs and
`host.json`. Record the printed index digest separately with the reservation
and build records.

## Verify a saved run offline

Use the measured source checkout with Python 3.11 or newer. The evidence
directory can move to another machine or operating system. Verification
reads both raw logs, recomputes both reports in memory, checks recorded
commands and executable hashes, and compares the kernel, CPU, affinity,
cgroup limits and build details across phases. Source and harness hashes
must match the local checkout, allowing LF or CRLF line endings. The
verifier leaves the evidence untouched and never launches either browser.

```sh
python3 -B scripts/dedicated_linux.py verify --out target/dedicated-linux
```

When an independently recorded digest is available, supply it as
`--index-sha256 "$SAVED_DIGEST"`. Without that pin, a replacement bundle
with a newly generated index can pass internal consistency checks. Even
with a pin, replay cannot prove physical exclusivity or remeasure the host.
The operator's reservation records remain necessary.

Missing, inconsistent or incorrect evidence causes a nonzero exit. A
complete, correct run that misses a timing threshold prints `verified=true`
and `accepted=false` and exits with status 1. Only an accepted comparison
returns zero. To preserve the recorded file hashes, avoid regenerating
reports in the evidence directory.

Review `correct`, `accepted` and both trials against the
[measurement gates](BENCHMARKS.md#measurements-and-gates) before making any
performance claim. Smoke reports always have `accepted=false`. Shared CI
measurements and offline previews cannot establish dedicated-host performance.
