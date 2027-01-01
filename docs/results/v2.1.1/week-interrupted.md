# Interrupted Windows stability trial · 1 January 2027

**The seven-day check remains open.** The [last checkpoint](week-interrupted.json)
records 6 hours, 28 minutes and 3 seconds of elapsed time. Windows reported
its last boot at 10:25:45.500 UTC, about 38 seconds after the checkpoint
at 10:25:07.397 UTC. The original driver was absent after the restart.
The file still says `running` because the driver never recorded shutdown.

| At the last completed round | Recorded value |
| --- | ---: |
| Concurrent sessions across four workers | 100 |
| Completed rounds | 389 |
| Passed session lifecycles | 38,900 |
| Failed or incomplete lifecycles | 0 |
| Loopback GET requests | 116,700 |
| Highest sampled combined working set | 239.2 MiB |
| Sampled working set budget | 512 MiB |

The [Windows x64 release executable](packages.json) ran the same synthetic
fixture once per minute. These counts measure repeated session lifecycles.
They cannot establish website compatibility or be added to another trial.

## Check the archived file

The unmodified checkpoint has SHA-256
`c8b671a9c484e031807fe1cf27e9b84e78775ab1a4469203b09c6fa77de40e5f`.
The command below uses the executable digest from `packages.json`.
Run it from the repository root.

```sh
python -B benchmarks/compat/seven_day.py check --checkpoint docs/results/v2.1.1/week-interrupted.json --version 2.1.1 --sha256 2389e70c300d28bbd7b3378728e44a914dc40e85f3e74f346f1478c843b1f739 --max-rss-mib 512
```

The [weekly checker](../../../benchmarks/compat/SEVEN_DAY.md) exits 1 with
`accepted: false`, `status: running_or_stopped` and `clean_exit: null`.
The boot time and driver state were observed separately on the host.
