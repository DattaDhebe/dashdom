# Reply bytes on the original 20 tasks

1 January 2027 · Windows 11 x64 GNU · Python 3.13.11. [Development worker](../playwright/)
from `75edc50`, source snapshot `0cd716c`. The [raw event stream](raw.jsonl)
includes source and binary digests. Each trial used the original warmup,
20 tasks across five groups, 40 paired blocks and balanced order. Each
side made 1,800 measured calls in each trial.

| Trial | Correct per side | 88cc799 response bytes | Development response bytes | Reduction |
| --- | ---: | ---: | ---: | ---: |
| 1 | 800/800 | 1,899,178 | 877,420 | 53.80% |
| 2 | 800/800 | 1,900,468 | 877,484 | 53.83% |

Both trials met the [50% target](../../../../GOAL.md). No retries,
timeouts or failed tasks. Startup is separate. See the [report](report.json),
[checksums](manifest.json) and full conversations for
[trial 1 baseline](1-baseline.jsonl.gz), [trial 1 candidate](1-candidate.jsonl.gz),
[trial 2 baseline](2-baseline.jsonl.gz) and [trial 2 candidate](2-candidate.jsonl.gz).
Bytes alone cannot establish token usage, cost or elapsed-time savings.
The archived [Lightpanda results](../../linux-whpx/) are a different comparison.

```sh
python -B scripts/test_measure_replies.py
python -B scripts/measure_replies.py --replay docs/results/launch/compact
python -B scripts/measure_replies.py --baseline target/replies-baseline-88cc799/dashdom.exe --candidate target/release/dashdom.exe --out target/compact-new
```

Use the original GNU baseline with the pinned digest in the report and
a fresh destination directory. Preserve failures and incomplete files.
