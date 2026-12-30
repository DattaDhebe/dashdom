# Repeat builds of DashDOM v2.1.0

The [candidate run](https://github.com/DattaDhebe/dashdom/actions/runs/52796117747) and [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945)
used commit [e3e76ec](https://github.com/DattaDhebe/dashdom/commit/e3e76ec0188861af3aff173d953c8974437f93cb).
Executable SHA-256 digests matched on **6 of 6** targets.
Each size links to its build job.

| Native target | SHA-256 | Candidate bytes | Release bytes |
| --- | --- | ---: | ---: |
| Linux x64 | Match | [11,896,672](https://github.com/DattaDhebe/dashdom/actions/runs/52796117747/job/163421545271) | [11,896,672](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253659) |
| Linux ARM64 | Match | [10,821,464](https://github.com/DattaDhebe/dashdom/actions/runs/52796117747/job/163421546382) | [10,821,464](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253694) |
| macOS x64 | Match | [11,535,472](https://github.com/DattaDhebe/dashdom/actions/runs/52796117747/job/163421545771) | [11,535,472](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253663) |
| macOS ARM64 | Match | [11,343,184](https://github.com/DattaDhebe/dashdom/actions/runs/52796117747/job/163421545999) | [11,343,184](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253611) |
| Windows x64 | Match | [12,132,864](https://github.com/DattaDhebe/dashdom/actions/runs/52796117747/job/163421545938) | [12,132,864](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253606) |
| Windows ARM64 (CI only) | Match | [10,930,688](https://github.com/DattaDhebe/dashdom/actions/runs/52796117747/job/163421545998) | [10,930,688](https://github.com/DattaDhebe/dashdom/actions/runs/52798388945/job/163429253146) |

[Candidate measurements](candidate.json) · [Release measurements](../../v2.1.0/hosted.json) · [Full digests and sizes](comparison.json)

This comparison covers executable bytes from two GitHub-hosted runs.
It leaves archive metadata and signatures unchecked. A match on these runners
does not establish reproducibility with an independent toolchain or host.

Run this command from the source root with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v2.1.0/candidate.json docs/results/v2.1.0/hosted.json --check docs/results/rebuilds/v2.1.0/comparison.json
```

Add `--require-all` to fail if any executable digest differs.
