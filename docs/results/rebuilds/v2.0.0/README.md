# Repeat builds of DashDOM v2.0.0

The [candidate run](https://github.com/DattaDhebe/dashdom/actions/runs/52748824353) and [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105)
used commit [89a3f59](https://github.com/DattaDhebe/dashdom/commit/89a3f598b6b4fa348efd0a59db66ef29e687c2f9).
Executable SHA-256 digests matched on **6 of 6** targets.
Each size links to its build job.

| Native target | SHA-256 | Candidate bytes | Release bytes |
| --- | --- | ---: | ---: |
| Linux x64 | Match | [11,865,408](https://github.com/DattaDhebe/dashdom/actions/runs/52748824353/job/163260303149) | [11,865,408](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310177) |
| Linux ARM64 | Match | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52748824353/job/163260303095) | [10,755,928](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310319) |
| macOS x64 | Match | [11,498,264](https://github.com/DattaDhebe/dashdom/actions/runs/52748824353/job/163260303078) | [11,498,264](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310367) |
| macOS ARM64 | Match | [11,305,776](https://github.com/DattaDhebe/dashdom/actions/runs/52748824353/job/163260302974) | [11,305,776](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310285) |
| Windows x64 | Match | [12,099,584](https://github.com/DattaDhebe/dashdom/actions/runs/52748824353/job/163260302896) | [12,099,584](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267310216) |
| Windows ARM64 (CI only) | Match | [10,899,968](https://github.com/DattaDhebe/dashdom/actions/runs/52748824353/job/163260302493) | [10,899,968](https://github.com/DattaDhebe/dashdom/actions/runs/52750903105/job/163267309853) |

[Candidate measurements](candidate.json) · [Release measurements](../../v2.0.0/hosted.json) · [Full digests and sizes](comparison.json)

This comparison covers executable bytes from two GitHub-hosted runs.
It leaves archive metadata and signatures unchecked. A match on these runners
does not establish reproducibility with an independent toolchain or host.

Run this command from the source root with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v2.0.0/candidate.json docs/results/v2.0.0/hosted.json --check docs/results/rebuilds/v2.0.0/comparison.json
```

Add `--require-all` to fail if any executable digest differs.
