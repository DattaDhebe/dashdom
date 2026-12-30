# Repeat builds of DashDOM v2.0.1

The [candidate run](https://github.com/DattaDhebe/dashdom/actions/runs/52761524206) and [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074)
used commit [988061b](https://github.com/DattaDhebe/dashdom/commit/988061b09bb71f1d93e01fd607a937331a406894).
Executable SHA-256 digests matched on **6 of 6** targets.
Each size links to its build job.

| Native target | SHA-256 | Candidate bytes | Release bytes |
| --- | --- | ---: | ---: |
| Linux x64 | Match | [11,872,384](https://github.com/DattaDhebe/dashdom/actions/runs/52761524206/job/163303207136) | [11,872,384](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309884351) |
| Linux ARM64 | Match | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52761524206/job/163303206840) | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309884248) |
| macOS x64 | Match | [11,515,864](https://github.com/DattaDhebe/dashdom/actions/runs/52761524206/job/163303206909) | [11,515,864](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309883992) |
| macOS ARM64 | Match | [11,323,632](https://github.com/DattaDhebe/dashdom/actions/runs/52761524206/job/163303206796) | [11,323,632](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309884197) |
| Windows x64 | Match | [12,108,288](https://github.com/DattaDhebe/dashdom/actions/runs/52761524206/job/163303206839) | [12,108,288](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309884450) |
| Windows ARM64 (CI only) | Match | [10,907,136](https://github.com/DattaDhebe/dashdom/actions/runs/52761524206/job/163303206469) | [10,907,136](https://github.com/DattaDhebe/dashdom/actions/runs/52763478074/job/163309883651) |

[Candidate measurements](candidate.json) · [Release measurements](../../v2.0.1/hosted.json) · [Full digests and sizes](comparison.json)

This comparison covers executable bytes from two GitHub-hosted runs.
It leaves archive metadata and signatures unchecked. A match on these runners
does not establish reproducibility with an independent toolchain or host.

Run this command from the source root with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v2.0.1/candidate.json docs/results/v2.0.1/hosted.json --check docs/results/rebuilds/v2.0.1/comparison.json
```

Add `--require-all` to fail if any executable digest differs.
