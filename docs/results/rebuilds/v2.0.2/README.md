# Repeat builds of DashDOM v2.0.2

The [candidate run](https://github.com/DattaDhebe/dashdom/actions/runs/52776984993) and [release run](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300)
used commit [c1888f0](https://github.com/DattaDhebe/dashdom/commit/c1888f019306652cf2ff5dafb8ff395bb2323bb0).
Executable SHA-256 digests matched on **6 of 6** targets.
Each size links to its build job.

| Native target | SHA-256 | Candidate bytes | Release bytes |
| --- | --- | ---: | ---: |
| Linux x64 | Match | [11,876,464](https://github.com/DattaDhebe/dashdom/actions/runs/52776984993/job/163355898900) | [11,876,464](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364226056) |
| Linux ARM64 | Match | [10,821,464](https://github.com/DattaDhebe/dashdom/actions/runs/52776984993/job/163355898410) | [10,821,464](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364225964) |
| macOS x64 | Match | [11,520,864](https://github.com/DattaDhebe/dashdom/actions/runs/52776984993/job/163355898656) | [11,520,864](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364226054) |
| macOS ARM64 | Match | [11,324,448](https://github.com/DattaDhebe/dashdom/actions/runs/52776984993/job/163355897948) | [11,324,448](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364226132) |
| Windows x64 | Match | [12,112,384](https://github.com/DattaDhebe/dashdom/actions/runs/52776984993/job/163355898448) | [12,112,384](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364225889) |
| Windows ARM64 (CI only) | Match | [10,912,256](https://github.com/DattaDhebe/dashdom/actions/runs/52776984993/job/163355898268) | [10,912,256](https://github.com/DattaDhebe/dashdom/actions/runs/52779427300/job/163364225563) |

[Candidate measurements](candidate.json) · [Release measurements](../../v2.0.2/hosted.json) · [Full digests and sizes](comparison.json)

This comparison covers executable bytes from two GitHub-hosted runs.
It leaves archive metadata and signatures unchecked. A match on these runners
does not establish reproducibility with an independent toolchain or host.

Run this command from the source root with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v2.0.2/candidate.json docs/results/v2.0.2/hosted.json --check docs/results/rebuilds/v2.0.2/comparison.json
```

Add `--require-all` to fail if any executable digest differs.
