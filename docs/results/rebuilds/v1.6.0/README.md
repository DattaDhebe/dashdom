# Repeat builds of DashDOM v1.6.0

The [candidate run](https://github.com/DattaDhebe/dashdom/actions/runs/52711051551) and [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677)
used commit [b4b6afd](https://github.com/DattaDhebe/dashdom/commit/b4b6afd616adbbe1b488eaa0feec12d5a3988c09).
Executable SHA-256 digests matched on **4 of 6** targets.
Each size links to its build job.

| Native target | SHA-256 | Candidate bytes | Release bytes |
| --- | --- | ---: | ---: |
| Linux x64 | Match | [11,607,296](https://github.com/DattaDhebe/dashdom/actions/runs/52711051551/job/163133082375) | [11,607,296](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151575811) |
| Linux ARM64 | Match | [10,559,256](https://github.com/DattaDhebe/dashdom/actions/runs/52711051551/job/163133081891) | [10,559,256](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576499) |
| macOS x64 | Match | [11,198,528](https://github.com/DattaDhebe/dashdom/actions/runs/52711051551/job/163133082376) | [11,198,528](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576301) |
| macOS ARM64 | Match | [11,041,136](https://github.com/DattaDhebe/dashdom/actions/runs/52711051551/job/163133082297) | [11,041,136](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576290) |
| Windows x64 | Different | [11,762,688](https://github.com/DattaDhebe/dashdom/actions/runs/52711051551/job/163133082314) | [11,762,688](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576390) |
| Windows ARM64 (CI only) | Different | [10,606,080](https://github.com/DattaDhebe/dashdom/actions/runs/52711051551/job/163133082517) | [10,606,080](https://github.com/DattaDhebe/dashdom/actions/runs/52716558677/job/163151576379) |

[Candidate measurements](candidate.json) · [Release measurements](../../v1.6.0/hosted.json) · [Full digests and sizes](comparison.json)

This comparison covers executable bytes from two GitHub-hosted runs.
It leaves archive metadata and signatures unchecked. A match on these runners
does not establish reproducibility with an independent toolchain or host.

Run this command from the source root with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v1.6.0/candidate.json docs/results/v1.6.0/hosted.json --check docs/results/rebuilds/v1.6.0/comparison.json
```

Add `--require-all` to fail if any executable digest differs.
