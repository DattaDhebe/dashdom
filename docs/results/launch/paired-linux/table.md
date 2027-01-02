# Local Linux x64 paired reads

| Trial | Engine | Correct | Median ms | p95 ms | Tasks/s | Peak KiB | MCP calls | Reply bytes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | DashDOM | 800/800 | 1.749 | 7.515 | 351.94 | 16012 | 1,800 | 1,899,178 |
| 1 | Lightpanda | 800/800 | 6.179 | 11.178 | 153.24 | 31620 | 800 | 236,684 |
| 2 | DashDOM | 800/800 | 1.793 | 7.583 | 350.07 | 16948 | 1,800 | 1,900,468 |
| 2 | Lightpanda | 800/800 | 6.409 | 11.330 | 151.40 | 31336 | 800 | 236,717 |

Peak is the worker process high-water mark. Throughput uses the sum of task times.

| Trial | Group | DashDOM p95 ms | Lightpanda p95 ms | 5% guard |
| --- | --- | ---: | ---: | --- |
| 1 | documents | 1.722 | 5.689 | Pass |
| 1 | extraction | 2.108 | 6.733 | Pass |
| 1 | dynamic | 5.643 | 8.468 | Pass |
| 1 | forms | 9.449 | 10.629 | Pass |
| 1 | navigation | 2.802 | 13.315 | Pass |
| 2 | documents | 2.065 | 6.060 | Pass |
| 2 | extraction | 2.592 | 6.527 | Pass |
| 2 | dynamic | 5.725 | 8.883 | Pass |
| 2 | forms | 9.784 | 11.353 | Pass |
| 2 | navigation | 2.773 | 14.048 | Pass |

| Trial | Median paired block ratio | 95% bootstrap interval | Less time |
| --- | ---: | ---: | ---: |
| 1 | 0.4361 | 0.4193–0.4404 | 56.4% |
| 2 | 0.4318 | 0.4175–0.4427 | 56.8% |
