# First Linux protocol smoke

1 January 2027. Chromium was unavailable in this guest. DashDOM v2.1.1 and
Lightpanda 1.0.11 each passed 30/30 reads. This run used the same six-block
loopback procedure as the [three-engine run](../protocol-three/), with
two engines alternating launch order. Keep the timings separate.

[Table](table.md) · [Chart](correct.svg) · [Schedule and platform](report.json) · [Raw](raw.jsonl)

```sh
python -B benchmarks/compat/protocol_smoke.py --check docs/results/launch/protocol
```
