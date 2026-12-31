# What changed on the Rust Book page

The development build [256471c](https://github.com/DattaDhebe/dashdom/commit/256471ca8286b02925fb50db7a232bc8cae17845)
found the active chapter and the selected theme on the Rust Book index.
The [v2.1.1 source build](https://github.com/DattaDhebe/dashdom/commit/48b2e6520eba4cff2086258fd8ef36a97d53e4e4)
stopped on a JavaScript error. Both executables report version 2.1.1.
Use their source revisions and executable digests to distinguish them.

## Holding the page constant

The [replay](../../../benchmarks/compat/#rust-book-navigation-and-theme)
served the unmodified documentation from Rust 1.101.0 on loopback.
Both script-free controls found neither selected element. With JavaScript
enabled the reader waited 60 ms for the delayed theme update. The active
chapter had to read “The Rust Programming Language” and link to
`title-page.html`. The selected theme had to be “Auto”.

| Windows x64 executable | Scripts requested | Outcome |
| --- | ---: | --- |
| [v2.1.1 source](48b2e65-mdbook.json) | 8 | JavaScript error |
| [Development build](256471c-mdbook.json) | 8 | Both controls matched |
| [Chrome for Testing 159.0.8154.112](256471c-mdbook.json) | 8 | Both controls matched |

The reports contain the same 34 input hashes. During fixture development,
a Chrome attempt fetched only six scripts. The final harness increases
the local connection queue and rejects a missing script. The development
build supplies [media queries, scrolling and style reads](../../SPEC.md#desktop-media-and-style-queries)
and [URL fields on links](../../SPEC.md#link-url-components). It has no
graphical layout engine. This local experiment adds no public-site credit.

The [separate eight-URL run](mcp.json) passed 32 Markdown and 32 CSS
checks over four rounds with the v2.1.1 desktop bundle. The
[100-site Linux study](../web-reads/#development-build-256471c) checked a
different task on the public Rust Book page. Its heading was already in
the HTML. The public page went from four recorded exceptions to zero.

## Cost of the changes

We built both revisions locally with Rust 1.101.0 for Windows x64 GNU
using the same release profile. These are separate from the MSVC
downloads in the [six-browser comparison](../release-windows/).

| Build | Median per 20 tasks | P95 | Highest sampled private memory |
| --- | ---: | ---: | ---: |
| v2.1.1 source | 48.1 ms | 56.3 ms | 7.60 MiB |
| Development | 49.6 ms | 59.4 ms | 7.73 MiB |

The development build took longer in both schedules. The median
candidate-to-baseline time ratios were 1.047 and 1.038. The corresponding
95% bootstrap intervals were 1.028–1.074 and 1.007–1.057.
Each schedule contributed 40 measured rounds and reversed which worker
started first. The harness verified 1,600 timed tasks per build and
sampled memory separately at 1,600 task boundaries. Sampling can miss
brief peaks. The shared Windows 11 machine also ran a local endurance
trial once per minute. These results measure the combined changes.

The [paired report](paired.json) includes both executable digests.
Replay the [raw observations](paired.jsonl.gz) from the repository root.

```sh
python -B scripts/compare_builds.py --replay docs/results/document-256471c/paired.jsonl.gz
python -B scripts/test_compare_builds.py
python -B benchmarks/compat/test_mcp_reads.py
```
