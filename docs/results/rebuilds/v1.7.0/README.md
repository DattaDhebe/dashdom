# Repeat builds of DashDOM v1.7.0

The [candidate run](https://github.com/DattaDhebe/dashdom/actions/runs/52730115762) and [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52732276784)
used commit [e77ce2a](https://github.com/DattaDhebe/dashdom/commit/e77ce2abb43d9d04bab88b7adbcb176c2d2eba65).
Executable SHA-256 digests matched on **4 of 6** targets.
Each size links to its build job.

| Native target | SHA-256 | Candidate bytes | Release bytes |
| --- | --- | ---: | ---: |
| Linux x64 | Match | [11,826,448](https://github.com/DattaDhebe/dashdom/actions/runs/52730115762/job/163197218014) | [11,826,448](https://github.com/DattaDhebe/dashdom/actions/runs/52732276784/job/163204516892) |
| Linux ARM64 | Match | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52730115762/job/163197217911) | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52732276784/job/163204516936) |
| macOS x64 | Match | [11,459,016](https://github.com/DattaDhebe/dashdom/actions/runs/52730115762/job/163197217654) | [11,459,016](https://github.com/DattaDhebe/dashdom/actions/runs/52732276784/job/163204517098) |
| macOS ARM64 | Match | [11,266,272](https://github.com/DattaDhebe/dashdom/actions/runs/52730115762/job/163197217632) | [11,266,272](https://github.com/DattaDhebe/dashdom/actions/runs/52732276784/job/163204516953) |
| Windows x64 | Different | [12,051,968](https://github.com/DattaDhebe/dashdom/actions/runs/52730115762/job/163197217659) | [12,051,968](https://github.com/DattaDhebe/dashdom/actions/runs/52732276784/job/163204517052) |
| Windows ARM64 (CI only) | Different | [10,856,960](https://github.com/DattaDhebe/dashdom/actions/runs/52730115762/job/163197217399) | [10,856,960](https://github.com/DattaDhebe/dashdom/actions/runs/52732276784/job/163204516617) |

[Candidate measurements](candidate.json) · [Release measurements](../../v1.7.0/hosted.json) · [Full digests and sizes](comparison.json)

This comparison covers executable bytes from two GitHub-hosted runs.
It leaves archive metadata and signatures unchecked. A match on these runners
does not establish reproducibility with an independent toolchain or host.

Run this command from the source root with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v1.7.0/candidate.json docs/results/v1.7.0/hosted.json --check docs/results/rebuilds/v1.7.0/comparison.json
```

Add `--require-all` to fail if any executable digest differs.
