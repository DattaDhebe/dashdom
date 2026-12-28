# Linux process limits for one read or crawl

Use Python 3.11+ on Linux with a trusted DashDOM executable. Each command
starts a fresh browser process. Choose the executable and options in your
own application. Pass the page URL as a single argument. Keep the default
public network policy and treat the response as untrusted data.

```sh
python -B integrations/limits/run.py --binary target/release/dashdom \
  --cpu-seconds 10 --memory-mib 1024 --wall-seconds 30 \
  navigate https://example.org/ --overview

python -B integrations/limits/run.py --binary target/release/dashdom \
  --wall-seconds 60 crawl https://example.org/ --max-pages 3 --delay-ms 1000
```

Place wrapper options before `navigate` or `crawl` and browser options
after the URL. The wrapper accepts content, readiness and crawl settings,
including `--javascript` for crawling. It rejects network opt-ins, URLs with
credentials, profiles, checkpoints and MCP mode. The child receives no
stdin. Its stdout and stderr go directly to the caller.

| Option | Default | Allowed | Scope |
| --- | ---: | ---: | --- |
| `--cpu-seconds` | 10 | 1–300 | CPU time of each process |
| `--memory-mib` | 1,024 | 64–8,192 | Virtual address space of each process, in MiB |
| `--wall-seconds` | 30 | 1–900 | Total elapsed time for the job |

The worker sets [Linux resource limits](https://docs.python.org/3/library/resource.html)
before executing DashDOM. It keeps stricter inherited limits and disables
core dumps. Address space includes reserved mappings and thread stacks.
It can exceed resident memory substantially. The default worker count
is two unless the operator sets `TOKIO_WORKER_THREADS`.

The supervisor starts a [new process session](https://docs.python.org/3/library/subprocess.html#subprocess.Popen).
It waits with [`WNOWAIT`](https://docs.python.org/3/library/os.html#os.WNOWAIT)
to keep the leader's ID reserved during cleanup. On completion, expiry,
SIGINT, SIGHUP or SIGTERM, it kills remaining processes in the child's
group and reaps the leader. Normal child status passes through. The wrapper
returns 124 for wall timeout, 125 for setup failure, and 128 plus the signal
number for signal termination. Address-space exhaustion can also appear as
an application error. Discard partial output on failure.

These limits apply per process. They cannot restrict filesystem access,
cap total output, contain processes that leave the group or clean up after
the supervisor itself receives SIGKILL. For stronger isolation, run under
an unprivileged account with a restricted filesystem, network policy and
external group-wide resource controls.

## Test offline

```sh
python -B integrations/limits/test_limits.py --dashdom target/release/dashdom -v
```

Small local processes exercise CPU exhaustion, address space, timeouts,
signal handling and descendant cleanup. With `--dashdom` the suite also
checks that real reads and crawls reject a loopback destination.
