# DashDOM launch review

**Local review branch, 2 January 2027.** See the [twelve checkpoints and
next commands](../PROGRESS.md#launch-verification-on-worklaunch-evidence).
The default branch at `86a9d63` had [passing CI](https://github.com/DattaDhebe/dashdom/actions/runs/53165852886).
The first commit here includes the open shadow tree work that was in progress
at checkout. No hosted job has tested these changes yet.

**Proposed GitHub About text** (pending maintainer review)

> Get a computed value from a JavaScript page as JSON or Markdown with one local executable. A free, MIT-licensed Rust/QuickJS browser with a CLI, MCP and native Windows x64 support.

## What the evidence supports

* On the [train page](results/launch/train/windows-x64.json), Windows
  v2.1.1 returned “Loading timetable…” without JavaScript. With scripts,
  both the selected DOM node and the agent's Markdown included
  “G24 · 08:15 → 08:45 · Platform 3”.
* [v2.1.1 passed 64/64 checks](results/v2.1.1/) across eight URLs, two
  modes and four rounds. Five URLs belong to this project. These are
  repeated checks on the same pages. They cannot estimate compatibility across the web.
* With [Playwright 1.66.1](results/launch/playwright/), the extra
  component fixture passed 4/20 on the release and 20/20 on the development
  package in both Python and Node. The original matrix remains 116/117.
  The bridge still refuses to disclose a protected attribute.
* Against `88cc799`, [development MCP response bytes](results/launch/imports/)
  fell 53.80% and 53.83% in the two 40-block trials. Each side returned
  800 correct answers per trial. Byte counts do not measure model tokens,
  billing or elapsed time.
* DashDOM, Lightpanda and Chromium [each passed 30/30](results/launch/protocol-three/)
  variations of one scripted read in an offline Linux x64 VM. Use the
  cold and warm numbers only for that workload. The smoke test covers no live
  sites and establishes no general speed advantage.
* On the separate [20-task Linux workload](results/launch/paired-linux/),
  v2.1.1 took 56.4% and 56.8% less time than Lightpanda 1.0.11 by median
  paired block ratio. Both answered 1,600/1,600 timed tasks correctly.
  Lightpanda used fewer calls and returned fewer bytes.

## Build and replay

The Windows 11 x64 host ran build 26300, Rust and Cargo 1.101.0
(`x86_64-pc-windows-gnu`), Python 3.13.11, Node 24.22.3, npm 11.19.1,
Git 2.56.1 and Playwright 1.66.1. See [build prerequisites](DEVELOPMENT.md).
Use the [published ZIP](results/launch/installs/) for the Windows first run.
The binaries below all identify as `dashdom 2.1.1`. Check the digest
before interpreting results.

| Binary | Source | Executable SHA-256 |
| --- | --- | --- |
| Stable Windows MSVC | `48b2e6520eba4cff2086258fd8ef36a97d53e4e4` | `2389e70c300d28bbd7b3378728e44a914dc40e85f3e74f346f1478c843b1f739` |
| Development Windows GNU | `8d0d28e` | `e843421f86c03cabc8675fe36c70303b247169ab6b81eaf2fb3af6cf19bb14c6` |
| Earlier Windows GNU | `1527729` | `c769cb05a6c62193e19e6cacb04cb52656ea7a8d2c074d9610d1bb61f1716c6a` |

Run from the checkout root. The Windows checks used one Rust test thread
to avoid overlapping worker deadlines. With PowerShell, use the following
commands and stop on any failure. On other systems use the native binary
path and the equivalent environment variables.

```powershell
cargo fmt --all -- --check
cargo build --release --locked --bin dashdom
cargo clippy --locked --all-targets --all-features -- -D warnings
$env:DASHDOM_TEST_BIN = "$PWD\target\release\dashdom.exe"
$env:RUST_TEST_THREADS = "1"
cargo test --locked --all-targets
cargo test --locked --doc
python -B scripts/check_v1_contract.py $env:DASHDOM_TEST_BIN
python -B scripts/check_legacy_clients.py $env:DASHDOM_TEST_BIN
python -B scripts/check_home.py --dashdom $env:DASHDOM_TEST_BIN
python -B integrations/dashdom/test_needs_javascript.py --dashdom $env:DASHDOM_TEST_BIN --development
```

The local run passed formatting, Clippy, 700 Rust tests, two documentation
tests, the CLI/MCP checks and 14 scripted comparison tests. [Legacy
clients](results/launch/playwright/legacy.json) exercise 22 schemas and 11
requests. The [URL suite](results/launch/playwright/url.json) covers 987
cases. These counts describe different tests and should stay separate.

Replay saved measurements offline. Use PyYAML for issue form validation
and actionlint on PATH for the workflow checks.

```sh
python -B scripts/compare_windows_releases.py --readme README.md
python -B scripts/check_integrations.py
python -B scripts/check_contributing.py --form
python -B scripts/test_compare_windows_releases.py
python -B scripts/test_launch_install.py -v
python -B scripts/check_install_reports.py
python -B scripts/test_install_reports.py -v
python -B scripts/test_prepare_registry.py -v
python -B scripts/test_registry_listings.py -v
python -B scripts/check_registry_listings.py --check docs/results/launch/packages/listings-2027-01-01-utc.json
python -B benchmarks/compat/test_launch_pilot.py -v
python -B benchmarks/compat/test_pilot_journal.py -v
python -B benchmarks/compat/test_lightpanda_control.py -v
python -B benchmarks/compat/test_pilot_lp_source.py -v
python -B benchmarks/compat/test_pilot_examples.py -v
python -B benchmarks/compat/test_preflight_scripted.py -v
python -B benchmarks/compat/pilot_lp_source.py --check docs/results/launch/pilot-control/selenium.jsonl
python -B benchmarks/compat/launch_pilot.py --practice
python -B benchmarks/compat/launch_pilot.py --check docs/results/launch/pilot
python -B benchmarks/compat/launch_pilot.py --check docs/results/launch/pilot/v2
python -B benchmarks/compat/pilot_source.py --check docs/results/launch/pilot/v2/source.json
python -B benchmarks/compat/test_protocol_smoke.py -v
python -B benchmarks/compat/test_launch_pair.py -v
python -B benchmarks/test_bench.py -v
python -B scripts/test_measure_replies.py
python -B scripts/measure_replies.py --replay docs/results/launch/compact
python -B scripts/measure_replies.py --replay docs/results/launch/verification/compact
python -B scripts/measure_replies.py --replay docs/results/launch/imports/compact
python -B integrations/cdp/matrix/results.py docs/results/launch/imports/matrix.json --require-target
python -B integrations/cdp/matrix/render.py --check
python -B integrations/cdp/test_shadow.py --replay
python -B scripts/evidence_dashboard.py --check
python -B scripts/test_evidence_dashboard.py
actionlint .github/workflows/ci.yml .github/workflows/installs.yml examples/action-consumer/.github/workflows/board.yml
```

To repeat the browser checks, install the [Playwright dependencies](results/launch/playwright/#reproduce)
and run `python -B scripts/check_home.py --chrome "$CHROME"` with the
executable path in `CHROME`. Chrome for Testing 159.0.8154.112 passed both
languages, 320 and 1280 pixel widths, keyboard operation, clipboard fallback,
PNG export, 13 race link combinations and the 2,569,694-byte MP4 here.
The same test with just the independently updated [race page at 7f4d58f](https://github.com/DattaDhebe/dashdom/blob/7f4d58fba2590f30d3ab711d8ab11a395b7319a0/docs/race.html)
also exported the 10,665,877-byte three-chapter MP4 from `#video`.
These sizes identify the local downloads. Encoders can produce different sizes.
This branch leaves the race page unchanged.

For fresh runs, use new output directories. Follow the exact host and
dependency instructions in each report.

| Run | Instructions |
| --- | --- |
| First install, CLI and MCP | [Native archives and clean projects](results/launch/installs/) · [Action consumer](../examples/action-consumer/) |
| Script dependency and preview | [Read-only examples and draft for #7573](../integrations/dashdom/) · [Preview regression](TRAIN_RESULT.md) · [Windows walkthrough](WINDOWS_TRAIN.md) |
| Package checks | [Registry dry runs and post-install checks](results/launch/packages/) · [Bridge ZIP and both clients](results/launch/playwright/#package-for-a-clean-consumer) |
| Agent integrations | [Hermes and LangChain](../integrations/frameworks/SCRIPTED.md) · [agent-browser operations and gaps](../integrations/frameworks/AGENT_BROWSER.md) |
| Performance | [Three-engine Linux procedure](results/launch/protocol-three/) · [20-task paired rerun](results/launch/compact/) · [Final build replay](results/launch/imports/) |
| Dashboard and feedback | [Regeneration](EVIDENCE.md) · [Starter issues for review](STARTER_ISSUES.md) |

## Evidence still needed

1. Run the [native install workflow](../.github/workflows/installs.yml)
   on clean Windows x64, Linux x64 and ARM64, and both macOS architectures.
   Retain the five reports. Current execution covers Windows x64 temporary
   projects and clean offline Debian x64 and emulated ARM64 guests. Run the separate consumer
   with the reviewed Action pinned by commit and retain the failure checks.
2. Follow the [pilot review and rehearsal steps](results/launch/pilot/).
   All 30 pilot slots remain untested. A networked, isolated Linux host,
   independent site and task reviews and a Lightpanda worker with equivalent
   request policy, same-response control and quiet-window checks are needed.
   Use the [first-attempt journal](results/launch/pilot/#recording-a-first-attempt)
   to retain denied visits, misses and interruptions. Keep the practice run
   and the frozen studies separate.
3. Verify registry ownership before requesting any upload. The five
   published GitHub wheels failed strict Twine metadata validation.
   The corrected local candidates passed, have different hashes and need
   their own provenance. Do not republish or replace the original files.

## Maintainer release procedure

1. Review `git diff 86a9d63...work/launch-evidence`, the unresolved
   checks above and the [security policy](../SECURITY.md). With maintainer
   approval, run branch CI, verify each native job and repeat the sample
   consumer on the approved revision. Record failures as well as passes.
2. For a new release, select an unused version. Synchronize Cargo metadata
   and lockfile, SDK and package versions, MCP and plugin manifests,
   installers, workflows and install examples. Add measured results and
   remaining limits to the changelog. Repeat build, contract, native,
   [packaging and upgrade checks](results/launch/packages/) on that exact
   source. Record the full SHA. Keep v2.1.1 and historical measurements intact.
3. Only after explicit release authorization follow [Publishing each
   version](DEVELOPMENT.md#publishing-each-version) to tag the approved SHA.
   Verify all native archives, SDKs, wheels, checksums, notices, provenance
   and the MCP Registry record. Pin the new verified hashes in the installer
   and container. Check the downloaded executable against the public pages
   with `python -B benchmarks/compat/project_pages.py --current --dashdom PATH`.
4. For each separately authorized registry follow the [per-channel
   submission and consumer checks](results/launch/packages/) with the new
   version. Confirm the registry digest, fresh install, version, scripted
   result, both MCP profiles, upgrade and uninstall before advertising it.
   Leave GitHub About, issues, submissions and site deployment to the maintainer.
