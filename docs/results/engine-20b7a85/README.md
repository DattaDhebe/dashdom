# DashDOM engine checks for 20b7a85

[Source](https://github.com/DattaDhebe/dashdom/commit/20b7a8592e8ddf305457fa295790b4e17b45db50) · [CI run](https://github.com/DattaDhebe/dashdom/actions/runs/52604590914)

This v1.3 development build reports version 1.2.1 before the package
version change. Identify it by the commit and the executable digests.
The [Linux x64 job](https://github.com/DattaDhebe/dashdom/actions/runs/52604590914/job/162778936897)
passed [987 URL cases](urls.json), [57 scripted workflows](local-actions.json)
and [60 checks in ten concurrent sessions](sessions.json).
Both [Playwright clients](playwright-linux.json) passed 115 of 117 operations.

## Platform restrictions

All six hosts ran a short CPU expiry test, isolated two loopback origins
on different ports and checked that disposable calls started with fresh
storage. The [test names and job links](isolation.json) identify the selected
checks that ran on each platform.

| Host | Additional checks |
| --- | --- |
| [Linux ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52604590914/job/162778937489) | Landlock, seccomp and resource limits for normal and static workers |
| [Linux x64](https://github.com/DattaDhebe/dashdom/actions/runs/52604590914/job/162778936897) | Landlock, seccomp and resource limits for normal and static workers |
| [Windows ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52604590914/job/162778937637) | Windows Job limits and worker disposal after loss of CPU accounting |
| [Windows x64](https://github.com/DattaDhebe/dashdom/actions/runs/52604590914/job/162778937388) | Windows Job limits and worker disposal after loss of CPU accounting |
| [macOS ARM64](https://github.com/DattaDhebe/dashdom/actions/runs/52604590914/job/162778937337) | CPU, descriptor, file growth and core dump limits before launch |
| [macOS x64](https://github.com/DattaDhebe/dashdom/actions/runs/52604590914/job/162778937380) | CPU, descriptor, file growth and core dump limits before launch |

Read the [worker guide](../../../integrations/isolation/) for the exact
limits. Apple workers still have the host account's file permissions.
These tests cover configured worker modes. An [independent review](../../../integrations/isolation/REVIEW.md)
remains pending. The ordinary MCP command runs without an OS sandbox.

## Windows timing and memory

In two trials on a shared Windows 11 workstation, each browser completed
1,600 scored tasks correctly. The [timing report](timing/report.json)
contains 80 measured rounds of 20 tasks each after warmup. DashDOM used
MCP. Playwright 1.66.1 drove the other browsers. Each ratio divides the
corresponding median by DashDOM's median before rounding.

| Engine | Median | P95 | Time relative to DashDOM |
| --- | ---: | ---: | ---: |
| DashDOM | 106.2 ms | 425.7 ms | 1.0× |
| Playwright WebKit | 892.9 ms | 4,545.8 ms | 8.4× |
| Chrome for Testing | 1,041.5 ms | 3,182.5 ms | 9.8× |
| Brave | 1,309.8 ms | 3,144.6 ms | 12.3× |
| Microsoft Edge | 1,373.8 ms | 2,903.2 ms | 12.9× |
| Playwright Firefox | 1,762.5 ms | 13,066.8 ms | 16.6× |

The [separate memory run](memory/report.json) sampled each browser's
process tree after tasks. DashDOM's highest observed private memory
was 7.9 MiB and Chrome's was 665.1 MiB. Sampling can miss brief peaks.
These results describe one shared machine and the optimized Windows GNU
build of this commit. The Windows release ZIP uses the MSVC toolchain.

The [concurrent session check](sessions-windows.json) verified 60 state
checks with ten requests pending at the same time. The timing, memory
and session reports identify the same executable by SHA-256. The local
server reported connection resets during browser shutdown. Replay checked
the required requests and results for each completed task.

[Replay the animation](https://dattadhebe.github.io/dashdom/browsers.html?build=20b7a85) ·
[Raw timing records](timing/raw.jsonl.gz) · [Memory samples](memory/samples.jsonl.gz) ·
[Previous run](../engine-cf23c3d/)

Use Python 3.11 or later from the repository root to verify the original
samples, reports and chart.

    python -B scripts/replay_windows_build.py docs/results/engine-20b7a85
