# Repeat builds of the same commit

The [candidate](https://github.com/DattaDhebe/dashdom/actions/runs/52696964381)
and [release](https://github.com/DattaDhebe/dashdom/actions/runs/52700671026)
used commit [42b5fab](https://github.com/DattaDhebe/dashdom/commit/42b5fab74cb83340b2cc821922960bcc943c0bc6).
Four of six native executable digests matched across these two runs.

| Native target | SHA-256 comparison |
| --- | --- |
| Linux x64 | Match |
| Linux ARM64 | Match |
| macOS x64 | Match |
| macOS ARM64 | Match |
| Windows x64 | Different |
| Windows ARM64, CI only | Different |

[Candidate measurements](candidate.json) · [Release measurements](../../v1.5.0/hosted.json) · [Digests, sizes and job links](comparison.json)

The executable sizes matched on all six platforms. The published Windows
x64 executable contains a build-time value in its PE header. That observation
alone cannot account for every difference. The [PE specification](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format#debug-type)
explains how reproducible binaries can mark their timestamps.

This comparison covers the native executables on two hosted runs of the
same workflow. It does not test archive metadata, byte-for-byte reproduction
in a separate build environment, or the trustworthiness of a build service.
The [download checks](../../v1.5.0/) separately verified release assets
against the tagged build.

From the source root, run the comparator with Python 3.11 or later.

```sh
python -B scripts/compare_rebuilds.py docs/results/rebuilds/v1.5.0/candidate.json docs/results/v1.5.0/hosted.json --check docs/results/rebuilds/v1.5.0/comparison.json
```

Use `--require-all` to require all six targets to match. That stricter
command exits unsuccessfully on this historical pair.
