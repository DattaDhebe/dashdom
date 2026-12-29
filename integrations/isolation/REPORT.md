# Native worker report

Use [report.py](report.py) from the v1.3 development checkout to check
one trusted DashDOM worker before deploying a broker. It starts the
worker, completes MCP initialization and tool discovery, reads the
selected policy's resource settings and shuts down. It never calls a
page tool or supplies a URL. It creates no persistent profile or report
file. The command is independent of the shipping CLI, MCP and CDP APIs.

## Run locally

Run from the repository root with CPython 3.11+ and a trusted executable.
On Windows, append `.exe` to the executable path. The script imports the
checkout's [Win32 counter definitions](../../benchmarks/windows_usage.py)
automatically. Use the command that matches the deployment mode.

```sh
python -B integrations/isolation/report.py --dashdom target/release/dashdom
python -B integrations/isolation/report.py --dashdom target/release/dashdom.exe --windows-job
python -B integrations/isolation/report.py --dashdom target/release/dashdom --linux-sandbox
python -B integrations/isolation/report.py --dashdom target/release/dashdom --isolated-reads
python -B integrations/isolation/report.py --dashdom target/release/dashdom --macos-limits
```

The first command uses ordinary native workers on Windows, Linux and
macOS. The other commands require their named policy. A missing feature,
unsupported host, incompatible binary or unverifiable limit fails the
check. The command never retries in a different mode. It accepts neither
Docker settings nor private-network flags.

## Set smaller per-worker limits

The report and the [MCP broker](serve.py) accept the same CPU and memory
flags with `--windows-job`, `--linux-sandbox` or `--isolated-reads`.
The [macOS policy](#macos-worker-limits) accepts only the CPU option.
Specify each flag at most once. Omitting a flag keeps that limit at its
default. Unsupported modes and out-of-range values fail before launch.

| Flag | Windows Job | Linux sandbox and isolated reads |
| --- | --- | --- |
| `--cpu-seconds` | 1–120 cumulative user CPU seconds, default 120 | 1–120 cumulative process CPU seconds, default 120 |
| `--memory-mib` | 64–768 MiB process commit, default 768 | 64–1,024 MiB virtual address space, default 1,024 |

For example, check a Windows worker with 30 seconds of user CPU and
512 MiB of committed memory.

```powershell
python -B integrations/isolation/report.py --dashdom target/release/dashdom.exe --windows-job --cpu-seconds 30 --memory-mib 512
```

A successful report for this example has `requested.cpu_seconds` equal to
30 and `requested.memory_mib` equal to 512. The operating system must
report `verified.user_cpu_seconds` equal to 30 and
`verified.process_commit_bytes` equal to 536870912. On Linux check
`verified.cpu_seconds` and `verified.address_space_bytes`. A tighter
inherited limit is permitted. A wider limit fails the check.

Python callers can pass integer `cpu_seconds` and `memory_mib` keyword
arguments to [Worker](isolated_worker.py) with the corresponding native
policy enabled. Limits apply to each worker for its lifetime. They do
not impose a broker-wide quota or a wall-clock deadline. A very small
budget can prevent initialization or interrupt work. The launcher does
not retry with a larger budget.

## macOS worker limits

Use `--macos-limits` with a native macOS worker. The launcher requires
CPython 3.11+ and no external packages. The first command verifies one
worker. The second starts the broker with the same settings.

```sh
python3 -B integrations/isolation/report.py --dashdom target/release/dashdom --macos-limits --cpu-seconds 30
python3 -B integrations/isolation/serve.py --dashdom target/release/dashdom --macos-limits --cpu-seconds 30
```

The [launcher](macos_limits.py) sets both soft and hard resource limits
inside each child. It preserves stricter inherited values. CPU time is
cumulative per process and defaults to 120 seconds. Choose a whole number
from 1 through 120. Open files are capped at 256 descriptors. The size
limits for regular files and core dumps are zero. The broker's own limits
stay unchanged. Python callers can select `Worker(binary, macos_limits=True,
cpu_seconds=30)`.

The child reads back each limit before replacing itself with DashDOM.
It sends the four values through a dedicated pipe and closes it before
exec. The broker compares them with the expected values before sending
any MCP input. Missing, late or inconsistent confirmation aborts startup.
The report identifies this observation as `verified.source` equal to
`launcher-before-exec`. The independent macOS test checks inheritance in
a second interpreter after exec.

This policy imposes no memory or process-count ceiling. It rejects
`--memory-mib`, Docker and other worker policies. Workers retain the
host account's filesystem and network permissions. The file size limit
does not restrict reading, deleting or renaming files. Use a separate
trust boundary for untrusted workloads. Ordinary macOS workers keep
their existing behavior when the flag is omitted.

## What the report verifies

| Mode | Values checked at startup | Scope |
| --- | --- | --- |
| `native` | A live, independent worker and a usable MCP tool catalog | No additional broker quotas. This includes macOS Intel and Apple silicon. Existing host restrictions may still apply. |
| [Windows job](README.md#native-windows-jobs) | Job membership, last-handle termination flag, one active process and the selected process commit and user CPU limits | The worker retains the host account's file and network permissions. |
| [macOS limits](#macos-worker-limits) | CPU seconds, file descriptors, regular file size and core file size before exec | Resource limits only. The report makes no memory or filesystem isolation claim. |
| [Linux sandbox](README.md#native-linux-sandbox) | No new privileges, seccomp filter mode, one or two eligible CPUs, hard limits on address space, CPU, open files, file size and core dumps | Linux x64 or ARM64 with the launcher's required runtime, Landlock and seccomp support. The report also requires access to its own child's procfs status and resource limits. |
| [Linux isolated reads](README.md#isolated-reads-on-linux) | The same Linux checks plus the HTTPS-only launch option and compatibility with the two-tool static reader catalog | The command checks discovery only. It never sends an HTTPS request. |

The default Linux limits are at most 1 GiB of virtual address space, 120 seconds
of CPU time and 256 open files. File growth and core dumps have a zero
limit. Stricter inherited ceilings remain visible. CPU affinity describes
eligible logical CPUs. The separate CPU limit applies over the worker's
lifetime. The launcher must complete Landlock and seccomp installation.
For both Ubuntu x64 and ARM64 it checks the resolved loader and shared
library files on the descriptors used for Landlock. Each must be a
root-owned regular file without group or other write permissions or
set-user-ID and set-group-ID bits. The operator's worker binary and the
system resolver files can have other owners. The report reads back
filter mode and limits after exec. It cannot reconstruct the installed
rules, certify network policy or establish complete browser sandboxing.
The Windows flag check does not forcibly terminate a worker.

## Read the JSON

A normal invocation writes one ASCII JSON line of at most 2,048 bytes,
including the line ending. Exit status zero requires `ok` and
`clean_shutdown` to be true. The check requires a zero worker exit,
a stopped reply thread, closed pipes, released job handle where
applicable and removal of the temporary working directory.

| Field | Meaning |
| --- | --- |
| `schema` | Report format version 1 |
| `os`, `arch` | Host operating system and architecture reported by the runtime, which may differ from the executable under emulation |
| `mode`, `tools` | Requested policy and number of tools in its catalog |
| `requested` | The policy's requested ceilings, including any applicable defaults, when a budget flag was supplied. Omitted otherwise. |
| `verified` | Selected limits and settings read back from the OS. An empty object indicates ordinary native mode. |
| `discovery_elapsed_us` | Elapsed microseconds for worker startup, including initialization and tool discovery |
| `usage` | Observed child CPU time and peak memory for this one launch |

The observation window differs by platform. Windows reads user and
system CPU microseconds and peak working set bytes through discovery,
using the live child process handle. Linux and macOS use child accounting
through shutdown. The report converts Linux peak resident KiB to bytes.
macOS already supplies bytes. Linux sandbox and macOS limits measurements include the
launcher before exec. Use a fresh interpreter each time so previous
children cannot contribute to these totals.

Working set and peak resident bytes measure memory use. Windows committed
memory and Linux virtual address space are different limits. Avoid dividing
one by the other to estimate headroom. This report does not measure page
loads, throughput or total system memory.

A failure returns status 1 and a short reason without partial measurements.

```json
{"error":"policy-unverified","ok":false,"schema":1}
```

Check the selected mode and host first. `prior-child-usage` means this
interpreter already measured another child. `policy-unverified` means
at least one selected control could not be confirmed. `cleanup-failed`
means the worker did not pass every shutdown check. The report omits
executable and temporary paths, process IDs, environment contents, tool
descriptions, raw worker output and exception messages.

## Offline checks

The [budget tests](test_budget.py) check argument validation, launcher
handoff and stricter inherited limits with simulated counters. The
[report suite](test_report.py) checks output bounds, failure handling,
resource accounting and cleanup. The [Linux policy tests](test_linux_sandbox.py)
use simulated runtime files for both architectures. Supply `--dashdom` to
the report suite for real worker checks. The Linux option checks both
the sandbox and the static reader at default limits and again at 30 CPU
seconds and 512 MiB of address space.

```sh
python -B integrations/isolation/test_budget.py -v
python -B integrations/isolation/test_linux_sandbox.py -v
python -B integrations/isolation/test_report.py --dashdom target/release/dashdom -v
python -B integrations/isolation/test_report.py --dashdom target/release/dashdom.exe --windows-job -v
python -B integrations/isolation/test_report.py --dashdom target/release/dashdom --linux-sandbox -v
python -B integrations/isolation/test_report.py --dashdom target/release/dashdom --macos-limits -v
python -B integrations/isolation/test_macos_limits.py --dashdom target/release/dashdom -v
```
