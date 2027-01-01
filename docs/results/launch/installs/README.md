# Native install checks on 1 January 2027

## GitHub Actions

[All five native jobs passed](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666) on fresh GitHub-hosted
runners. Each downloaded the stable v2.1.1 archive from GitHub Releases,
checked its archive and executable hashes, ran the JavaScript-off and
JavaScript-on CLI controls, tested both MCP profiles, exercised four
expected failures and ran the composite Action. The workflow tested
[revision c805f08](https://github.com/DattaDhebe/dashdom/commit/c805f087cacbf3f79dc2f3f86791c09275f249d0).
The [separate consumer job](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759703862) used a
checkout pinned to `c93d8f22d0503db36e7159f77d63fa19e0a1cd90`.

| Hosted environment | Saved report | Job |
| --- | --- | --- |
| Windows Server 2025 x64 | [Windows](hosted/53204738666/native-windows-latest/native.json) | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759704065) |
| Linux 7.0.0 x64 | [Linux x64](hosted/53204738666/native-ubuntu-24.04/native.json) | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759704216) |
| Linux 7.0.0 ARM64 | [Linux ARM64](hosted/53204738666/native-ubuntu-24.04-arm/native.json) | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759704119) |
| macOS 15.8.3 Intel | [macOS x64](hosted/53204738666/native-macos-15-intel/native.json) | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759704091) |
| macOS 15.8.3 Apple silicon | [macOS ARM64](hosted/53204738666/native-macos-15/native.json) | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759704169) |

The [verification job](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759874435) downloaded
and checked all five artifacts together. The saved reports here reproduce
the JSON printed by the same jobs with log timestamps removed. The
[manifest](hosted/manifest.json) distinguishes hashes of the saved JSON
from GitHub's artifact ZIP digests. All timestamps are UTC.

## Earlier offline checks

The [v2.1.1 release](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1)
is commit `48b2e6520eba4cff2086258fd8ef36a97d53e4e4`. We used cached
release downloads. The [Windows report](windows-x64.json) records the
archive **and executable** hashes for all five targets, compared with the
[release record](../../v2.1.1/packages.json), `SHA256SUMS` and each
`.sha256` file. This run did not repeat the hosted download or the
[signed provenance check](../../../DEVELOPMENT.md#check-the-published-downloads).

| Environment | Archive suffix after `dashdom-2.1.1-` | Hashes | CLI, MCP and action runner script |
| --- | --- | --- | --- |
| [Windows 11 10.0.26300 AMD64](windows-x64.json), Python 3.13.11 | `x86_64-pc-windows-msvc.zip` | Passed | Passed in clean temporary projects on the existing host |
| [Linux 6.12.117+deb13-amd64 x86_64](linux-x64.json), glibc 2.41, Python 3.13.5 | `x86_64-unknown-linux-gnu.tar.gz` | Passed | Passed in a fresh QEMU guest with loopback only |
| [Linux 6.12.117+deb13-arm64 aarch64](linux-arm64.json), glibc 2.41, Python 3.13.5 | `aarch64-unknown-linux-gnu.tar.gz` | Passed | Passed in a [fresh QEMU guest](linux-arm64-guest.json) with emulated Cortex-A72 CPUs and loopback only |
| macOS Intel | `x86_64-apple-darwin.tar.gz` | Passed | Untested |
| macOS Apple silicon | `aarch64-apple-darwin.tar.gz` | Passed | Untested |

Windows ARM64 has no v2.1.1 native download. The earlier
[hosted builds](../../v2.1.1/#hosted-process-measurements) used different checks.
The table above records only the local checks. See [GitHub Actions](#github-actions)
for the separate hosted execution on both Macs and on Windows and Linux.

## Check the evidence

```sh
python -B scripts/check_install_reports.py
python -B scripts/test_install_reports.py -v
```

The default check validates the five hosted and three local environments against the
v2.1.1 pins, both tool catalogs, CLI and MCP answers, shutdown counts,
consumer outputs and four expected failures. The ARM64 record also binds
the report digest and offline guest settings.

For a future hosted run the workflow downloads its five `native-*`
artifacts into separate folders and checks them together. To repeat that
check after download, set `RUN_START` to the UTC workflow start in
`YYYY-MM-DDTHH:MM:SSZ` format. Use an empty output directory.

```sh
gh run download "$RUN_ID" --repo DattaDhebe/dashdom --pattern 'native-*' --dir native-reports
python -B scripts/check_install_reports.py --hosted native-reports --since "$RUN_START"
```

Confirm the run's repository, revision and job conclusions on GitHub.
Local report validation alone cannot prove their origin.

## What ran

The [checker](../../../../scripts/check_launch_install.py) launched a fresh
verified `dashdom 2.1.1`. It served only the [consumer HTML](../../../../examples/action-consumer/board.html)
at `http://127.0.0.1:<assigned-port>/`. With `ORIGIN` set to the URL
without the trailing slash, the equivalent invocations from PATH are

```sh
dashdom --version
dashdom --allow-private-network --allow-origin "$ORIGIN" navigate "$ORIGIN/" --no-js --extract="#departure"
dashdom --allow-private-network --allow-origin "$ORIGIN" navigate "$ORIGIN/" --extract="#departure"
```

All five hosted targets and the three local runs returned `Loading` and then `G24 on platform 3`. Reader
returned the first value with `dashdom_read`. Browser returned the second
with `dashdom_navigate` and `dashdom_extract`, then closed the page.

For each profile the checker created a separate empty project, compared
the [Codex preview](../../../INSTALL.md#connect-your-agent) against the
written TOML and ran its exact command. The second process added only the
temporary fixture flags above. Both answered `initialize` for protocol
`2025-11-25`, accepted `notifications/initialized`, listed the expected
one or 22 tools, and exited with status zero on EOF. The checker compared
text and structured replies. It tested the configured subprocess directly
without signing in to or running a model client.

The [sample consumer](../../../../examples/action-consumer/) ran in a
separate directory with temporary GitHub output and PATH files. Its real
CLI subprocess passed the text assertion. A wrong digest, absent selector,
wrong text and stalled loopback socket each failed without exporting an
installation. The timeout test substitutes the stalled socket for the
normal fixture server and uses a one-second deadline. Six additional
offline tests passed on all three systems. The YAML files were parsed locally.
The subsequent hosted run exercised the [remote checkout and the composite action](#github-actions).

## Repeat the checks

Run with Python 3.11 or later from the development checkout. Just the
native CLI requires no Python. With no `--downloads` argument, the checker
downloads the matching archive and checksum files from GitHub Releases.
Choose a fresh output name for each run.

```sh
python -B scripts/test_launch_install.py -v
python -B scripts/check_launch_install.py --output native.json
```

For the Windows capture the release downloads were already in
`target/publish-v211/downloads`. From the repository root we checked
the ZIP in PowerShell and exercised the extracted executable.

```powershell
$archive = ".\target\publish-v211\downloads\dashdom-2.1.1-x86_64-pc-windows-msvc.zip"
if ((Get-FileHash -Algorithm SHA256 $archive).Hash -ne "23afd7fb3541a8b17a802e44cbde14914d7634f8bdd7d8ca31201cc9029d0fe5") { throw "ZIP checksum mismatch" }
Expand-Archive -LiteralPath $archive -DestinationPath .\target\launch-windows
Push-Location -LiteralPath .\target\launch-windows
try { .\dashdom.exe --version } finally { Pop-Location }
target/tooling/python/python.exe -B scripts/check_launch_install.py --downloads target/publish-v211/downloads --all-archives --output docs/results/launch/installs/windows-x64.json
```

For each Linux guest, put its matching native archive, the archive's
`.sha256` file and `SHA256SUMS` in `downloads/`. Both guests used an
unprivileged account. Run these commands in a fresh directory per machine.
The [ARM64 environment record](linux-arm64-guest.json) includes installer and
package digests, the virtual machine command and six test names. Emulation
checks whether the ARM64 executable works. It gives no hardware timing.

```sh
mkdir results
python3 -B scripts/test_launch_install.py -v
case "$(uname -m)" in
  x86_64) target=linux-x64 ;;
  aarch64) target=linux-arm64 ;;
  *) exit 1 ;;
esac
python3 -B scripts/check_launch_install.py --downloads downloads --output "results/$target.json"
```
