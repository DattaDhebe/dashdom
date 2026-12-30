# Repeat builds of DashDOM v1.9.0

The [candidate run](https://github.com/DattaDhebe/dashdom/actions/runs/52743057995) and [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715)
used commit [0712d4d](https://github.com/DattaDhebe/dashdom/commit/0712d4da8eaa5a8d6d3126bba9fe502fe54b84f4).
Executable SHA-256 digests matched on **6 of 6** targets.
Each size links to its build job.

| Native target | SHA-256 | Candidate bytes | Release bytes |
| --- | --- | ---: | ---: |
| Linux x64 | Match | [11,865,104](https://github.com/DattaDhebe/dashdom/actions/runs/52743057995/job/163240860046) | [11,865,104](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385320) |
| Linux ARM64 | Match | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52743057995/job/163240860493) | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385767) |
| macOS x64 | Match | [11,497,376](https://github.com/DattaDhebe/dashdom/actions/runs/52743057995/job/163240860580) | [11,497,376](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385718) |
| macOS ARM64 | Match | [11,304,848](https://github.com/DattaDhebe/dashdom/actions/runs/52743057995/job/163240860559) | [11,304,848](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385825) |
| Windows x64 | Match | [12,099,584](https://github.com/DattaDhebe/dashdom/actions/runs/52743057995/job/163240860435) | [12,099,584](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385664) |
| Windows ARM64 (CI only) | Match | [10,900,480](https://github.com/DattaDhebe/dashdom/actions/runs/52743057995/job/163240860553) | [10,900,480](https://github.com/DattaDhebe/dashdom/actions/runs/52744993715/job/163247385827) |

[Candidate measurements](candidate.json) · [Release measurements](../../v1.9.0/hosted.json) · [Full digests and sizes](comparison.json)

This comparison covers executable bytes from two GitHub-hosted runs.
It leaves archive metadata and signatures unchecked. A match on these runners
does not establish reproducibility with an independent toolchain or host.

Run this command from the source root with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v1.9.0/candidate.json docs/results/v1.9.0/hosted.json --check docs/results/rebuilds/v1.9.0/comparison.json
```

Add `--require-all` to fail if any executable digest differs.
