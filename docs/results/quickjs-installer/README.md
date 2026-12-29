# QuickJS browser binding experiment

On a Windows x64 workstation, the smaller installer cut warm VM setup
time by about **24%** in both series. It won 31 of 32 warm pairs. The first
installation was slower in one series and faster in the other. A separate
100-session endurance check was scheduled every 60 seconds on this host.

Both optimized library tests started from
[5f3cf6e](https://github.com/DattaDhebe/dashdom/commit/5f3cf6e55b3a84b44bdd2fa95107be630234d088),
which identified itself as v1.3.0. The candidate added the
[experimental installer change](installer.patch) to that snapshot.
The [test instrumentation](instrumentation.patch) and
[measurement module](quick150.rs) ran outside the distributed binaries.
These figures describe that experiment only. They do not measure the
subsequent v1.5 development build or a packaged release.

## Measurements

[First series](first.json) · [Reversed series](second.json)

| Series | Phase | Base ms | Candidate ms | Paired change | Wins |
| --- | --- | ---: | ---: | ---: | ---: |
| First | Cold bindings | 11.937 | 13.557 | +4.015% | 6/12 |
| First | Cold VM through bindings | 12.580 | 14.245 | +3.608% | 6/12 |
| First | Warm bindings | 1.696 | 1.289 | -28.035% | 11/12 |
| First | Warm VM through bindings | 2.057 | 1.623 | -24.227% | 11/12 |
| Reversed | Cold bindings | 20.322 | 17.912 | -12.067% | 12/20 |
| Reversed | Cold VM through bindings | 21.358 | 18.862 | -12.014% | 12/20 |
| Reversed | Warm bindings | 2.146 | 1.539 | -25.958% | 20/20 |
| Reversed | Warm VM through bindings | 2.580 | 1.940 | -24.092% | 20/20 |

Each process contributed one cold value and the median of 120 or 80 warm
values. Every sample created a fresh JavaScript runtime and document.
Warm samples reused only immutable installer bytecode. Time columns show
independent medians across processes. Paired change uses the median of
candidate times divided by their paired baseline times. Negative values
mean faster. The longer interval begins before runtime creation. Neither
interval includes process launch, HTML parsing, network access or page
script execution.

Removing the bundled source and debug information reduced serialized
bytecode from **311,188 to 65,525 bytes**. The first page also reloads
the stripped bytes after compilation in a temporary runtime. Built-in
browser methods now return native-style source and lose debug locations.
Tests checked classic and module function source, live DOM and event
bindings, and separate globals and prototypes in two open tabs. Private
memory and end-to-end browser performance were outside this experiment.

## Replay offline

Python 3.11 or later can verify the archived files, process order,
6,080 warm samples and 64 cold samples, and recompute this table.

```sh
python -B docs/results/quickjs-installer/replay.py
```

To reconstruct both test inputs, use a checkout containing the base Git
object and a new output directory. This step also checks the clean and
instrumented source digests. The original file comment in `quick150.rs`
is retained to preserve its digest.

```sh
python -B docs/results/quickjs-installer/replay.py --prepare ../installer-study
```

For an independent timing run, use locally cached crates and a matching
toolchain. Run the following in each generated directory, `base` and
`work`. The recorded builds used Rust 1.101.0 on Windows GNU.

```sh
cargo test --offline --locked --release --lib --no-run --jobs 1
QUICK150_SAMPLES=120 cargo test --offline --locked --release --lib -- --ignored --exact script::quick150::measure --test-threads=1 --nocapture
```

The driver prints one `QUICK150=` row per process in nanoseconds. Discard
one process per variant before each series. Alternate order in 12 pairs,
starting with the baseline. Repeat with 80 warm samples for 20 pairs,
starting with the candidate. Use the printed intervals for comparisons.
The driver does not time Cargo or the surrounding shell.
