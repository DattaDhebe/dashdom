# Repeat builds of DashDOM v1.8.0

The [candidate run](https://github.com/DattaDhebe/dashdom/actions/runs/52736710085) and [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482)
used commit [bd87436](https://github.com/DattaDhebe/dashdom/commit/bd87436f01cb4864ca2b4bd2f00bc5b75a5de498).
Executable SHA-256 digests matched on **4 of 6** targets.
Each size links to its build job.

| Native target | SHA-256 | Candidate bytes | Release bytes |
| --- | --- | ---: | ---: |
| Linux x64 | Match | [11,852,208](https://github.com/DattaDhebe/dashdom/actions/runs/52736710085/job/163219542537) | [11,852,208](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226198209) |
| Linux ARM64 | Match | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52736710085/job/163219542342) | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226197990) |
| macOS x64 | Match | [11,484,160](https://github.com/DattaDhebe/dashdom/actions/runs/52736710085/job/163219542433) | [11,484,160](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226198135) |
| macOS ARM64 | Match | [11,304,000](https://github.com/DattaDhebe/dashdom/actions/runs/52736710085/job/163219542250) | [11,304,000](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226197900) |
| Windows x64 | Different | [12,085,760](https://github.com/DattaDhebe/dashdom/actions/runs/52736710085/job/163219542234) | [12,085,760](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226198011) |
| Windows ARM64 (CI only) | Different | [10,888,192](https://github.com/DattaDhebe/dashdom/actions/runs/52736710085/job/163219541965) | [10,888,192](https://github.com/DattaDhebe/dashdom/actions/runs/52738702482/job/163226197697) |

[Candidate measurements](candidate.json) · [Release measurements](../../v1.8.0/hosted.json) · [Full digests and sizes](comparison.json)

This comparison covers executable bytes from two GitHub-hosted runs.
It leaves archive metadata and signatures unchecked. A match on these runners
does not establish reproducibility with an independent toolchain or host.

Run this command from the source root with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v1.8.0/candidate.json docs/results/v1.8.0/hosted.json --check docs/results/rebuilds/v1.8.0/comparison.json
```

Add `--require-all` to fail if any executable digest differs.
