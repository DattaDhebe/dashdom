# Registry preparation for DashDOM v2.1.1

Local checks on Windows 11 x64, 1 January 2027. The [GitHub release](../../v2.1.1/#packages-and-upgrades)
is available. **No packages were submitted and no registry ownership was
verified.** Use the [GitHub install paths](../../../DISTRIBUTION.md).

## Public listings

| Catalog | Read-only check | Observed result |
| --- | --- | --- |
| npm | [Public package metadata](https://registry.npmjs.org/dashdom) | HTTP 404 |
| PyPI | [Project metadata](https://pypi.org/pypi/dashdom/json) | HTTP 404 |
| crates.io | [Crate metadata](https://crates.io/api/v1/crates/dashdom) | HTTP 404 |
| WinGet | `winget search --id DattaDhebe.DashDOM --exact --source winget --disable-interactivity` | No matching ID. A separate GitHub directory lookup returned HTTP 403. |

The first three checks were unauthenticated HTTPS GETs. Repeat them before
release. None of these results reserves a name or proves who can publish.
Keep registry credentials and uploads outside this verification workflow.

## First publication review

**2 January 2027, 03:17 IST.** A [second check](listings-2027-01-01-utc.json)
at 21:47 UTC on 1 January returned the expected HTTP 404 response for
each of the three package names and the [WinGet manifest directory](https://api.github.com/repos/microsoft/winget-pkgs/contents/manifests/d/DattaDhebe/DashDOM).
This time GitHub answered the directory query. Separately, WinGet
1.30.320 returned no match for the exact ID (exit code `0x8A150014`).
The registry responses contain no account or owner information.

Replay these [read-only checks](../../../../scripts/check_registry_listings.py)
offline with Python 3.11 or newer.

```sh
python -B scripts/test_registry_listings.py -v
python -B scripts/check_registry_listings.py --check docs/results/launch/packages/listings-2027-01-01-utc.json
```

For fresh listings, choose an unused output file and run the last command
on Windows. No registry login is needed to run these checks.

```sh
python -B scripts/check_registry_listings.py --live listings-new.json
winget search --id DattaDhebe.DashDOM --exact --source winget --disable-interactivity
```

The Python checker sends four fixed HTTPS GETs. A listing, unexpected
response, access refusal, redirect or timeout returns a nonzero exit code
and requires review. A zero exit code means only that all four endpoints
returned their known missing-entry responses. A registry can still block
a name or assign it before release.

| Channel | What the maintainer needs to establish |
| --- | --- |
| npm | Confirm the intended account privately with [npm whoami](https://docs.npmjs.com/cli/v11/commands/npm-whoami/) against the public registry. For a new name, [staging](https://docs.npmjs.com/staged-publishing/) creates a public placeholder. Treat staging as publication requiring approval. |
| PyPI | Confirm the intended account or review a [pending trusted publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/) for the exact repository, release workflow and environment. Pending publishers do not reserve a name. |
| crates.io | Check the intended account and verified email. [Cargo's first publication guide](https://doc.rust-lang.org/cargo/reference/publishing.html) explains how first publication assigns a name. |
| WinGet | Confirm the exact ID, installer, manifest and authorized submitter. The [community repository](https://learn.microsoft.com/en-us/windows/package-manager/package/repository) accepts manifests through public pull requests and review. Package discovery requires indexing in the client source. |

Keep account details and approval records private. Stop if a name appears
in a new lookup until the maintainer has verified the existing listing,
publish rights and version history. No account changes, staging, uploads
or submissions were performed.

## What passed

* All 30 cached assets and five platform executables matched the
  [stable release report](../../v2.1.1/packages.json). The [provenance record](../../v2.1.1/provenance.json)
  identifies the original workflows. This run used local digests.
* [npm 11.19.1 dry run](npm-dry-run.json) inspected the release tarball
  with 17 entries. The CLI warned that actual publication requires login.
  Node 24.22.3 and Python 3.13.11 with uv 0.14.0 upgraded the GitHub
  packages from 2.1.0 to 2.1.1 in an isolated Windows project. Both
  installed SDKs passed static and scripted MCP tests. A second clean
  project ran the [npm instructions](../../../DISTRIBUTION.md#npm),
  printed `dashdom 2.1.1` and removed the package with `npm uninstall`.
* Twine 7.0.0 strict checks initially failed on **all five GitHub wheels**
  for missing description content type. The [preparation script](../../../../scripts/prepare_registry.py)
  creates separate, unsigned [PyPI candidates](candidates.json) with
  `Description-Content-Type: text/plain` and recomputed `RECORD` entries.
  All five passed `twine check --strict`. During the initial review the
  Windows candidate passed a fresh SDK install and the four others
  passed archive validation. See the separate [native consumer checks](#install-the-reviewed-candidates-in-a-disposable-project).
  Native bytes, clients, MIT license and notices were checked against
  the release. Never apply the original wheel attestations to the candidates.
* WinGet 1.30.320 validated the project's three YAML files. They matched
  the archived manifests after newline normalization and target the
  verified x64 ZIP. No Windows package was installed through WinGet.
* Cargo 1.101.0 on Windows GNU packaged 126 files from the tagged source,
  built the crate, installed it in a private prefix and passed the v1 CLI
  and 22-tool MCP contract. The publication dry run needed the public
  index, then passed in a separate credential-free Cargo home and skipped
  upload. The dry-run and offline crate hashes both matched
  `8f0e252fd25cbfafc6c323ebedf992a3d92e947632b3dda20ff9ea452bc4572a`.
  Cargo warned about the omitted `static_reader`
  example in v2.1.1. The development manifest already includes it.
* [Review digests](report.json) separate the GitHub originals, local
  source crate and registry candidates. Hashes of checkout files can vary
  with line endings. The reviewed artifacts remain local.

## Wheel metadata follow-up

On 2 January 2027, rebuilding all five v2.1.1 wheels from the verified
native archives reproduced the [GitHub files](../../v2.1.1/packages.json)
byte for byte. The five repaired review copies matched the original
[candidate digests](candidates.json) and passed Twine 7.0.0 strict checks.

For releases after v2.1.1, the [wheel builder](../../../../scripts/package_wheel.py)
reads the summary from `pyproject.toml` and declares the plain-text
description when it creates the wheel. The review script copies these
wheels unchanged and rejects missing, duplicate or unexpected description
types. Only v2.1.1 uses the repair step.

All five platform tags passed `twine check --strict` in a simulated
2.1.2 build with placeholder executables. The [offline tests](../../../../scripts/test_prepare_registry.py)
also check that staging preserves the wheel bytes. These fixtures test
packaging only. Native installs still need verification for each release.

## Install the reviewed candidates in a disposable project

The [consumer check](../../../../scripts/check_registry_consumer.py) uses
two original GitHub wheels and two npm archives for the running platform.
It checks the release hashes before rebuilding the v2.1.1 review wheel,
then checks the resulting bytes against [the candidate record](candidates.json).
An exact digest mismatch stops the test before installation.

Use Python 3.11+ with venv and pip, Node 20+ and npm. Run from the
repository root. For an offline rerun, reuse the four original files in
`target/review-inputs` and skip the download command. The optional
download uses curl against fixed GitHub release URLs. Choose a new folder
for a fresh download.

```sh
python -B scripts/test_registry_consumer.py -v
python -B scripts/check_registry_consumer.py --download target/review-inputs
python -B scripts/check_registry_consumer.py --verify target/review-inputs
```

The verification step uses two isolated projects. One installs the
reviewed pair directly. The other starts with v2.1.0, verifies both
workers and upgrades in place. Both check the CLI version, the npm
command, each native executable's SHA-256 and both MCP profiles through
the installed Python and Node clients. The pages run on loopback.
Both projects uninstall the packages and check for leftover commands,
modules and package metadata. No registry account is required.

On Windows x64, Python 3.13.11 with `--uv` pointing to uv 0.14.0
passed both paths on 2 January 2027 using the cached GitHub files.
The [CI workflow](../../../../.github/workflows/ci.yml) runs the five
native consumer checks with pip on pushes to `codex/launch-native-check`.
Each successful job prints `DASHDOM_CANDIDATE_OK` followed by JSON
containing the platform, versions, three digests and check results.
These are local review packages. No candidate receives the original
wheel's attestation or gets uploaded to a registry.

### Hosted package checks

On 2 January 2027, [five native runners](https://github.com/DattaDhebe/dashdom/actions/runs/53247512114)
checked the Python wheel and npm archive using the code at `03061df`.
Each passed the fresh v2.1.1 install, upgrade from v2.1.0 and uninstall.
Both clients exercised Reader and the opt-in browser. The four GitHub
asset downloads per target were automated and can affect download counts.

| Target | Job log |
| --- | --- |
| Linux x64 | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53247512114/job/164896908149) |
| Linux ARM64 | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53247512114/job/164896908312) |
| Windows x64 | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53247512114/job/164896908253) |
| macOS Apple silicon | [Passed](https://github.com/DattaDhebe/dashdom/actions/runs/53247512114/job/164896908251) |
| macOS Intel | [Download failed](https://github.com/DattaDhebe/dashdom/actions/runs/53247512114/job/164896908198) · [Retry passed](https://github.com/DattaDhebe/dashdom/actions/runs/53247512114/job/164900624347) |

The first Intel job could not resolve `github.com` for the first download.
It ended before installing either package. The retry used the same commit.
The [saved results](hosted-consumers.json) preserve that failure and
the five successful `DASHDOM_CANDIDATE_OK` records. Run
`python -B scripts/test_registry_consumer.py -v` offline to check the
target list, versions, profiles and hashes against [the candidates](candidates.json).
Windows ARM64 has a development runtime check and no v2.1.1 SDK package.

## npm archive replay

On 2 January 2027, the [npm builder](../../../../scripts/package_npm.py)
reproduced **24 cached tarballs byte for byte** on Windows x64 with Python
3.13.11. The check covered v0.1.0 through v2.1.1 except v1.2.0. The
[v1.2.0 workflow](https://github.com/DattaDhebe/dashdom/actions/runs/52601347819)
skipped packaging and release after a failed test. [v1.2.1](../../v1.2.1/)
was the first 1.2 package. For each published version we checked the five
native archives and original tarball against the cached `SHA256SUMS`,
then rebuilt with the tagged license and, from v1.7.0, the tagged SDK.
The v2.1.1 result also matched the [pinned digest](../../v2.1.1/packages.json).

The builder preserves the descriptions used before and after v0.7.0
and normalizes the license to LF. Using the current SDK in place of
the tagged files changed two members in v1.7.0 and v1.8.0. For a replay,
always use the matching tag. The [offline tests](../../../../scripts/test_package_npm.py)
compare simulated v2.1.1 and v2.1.2 packages built with the same fixtures.
Only the version and new description in `package.json` differ. All 17
file modes and the other 16 files match.

## Repeat locally

Use a complete checkout with the annotated v2.1.1 tag. Download the
[release files and metadata](../../v2.1.1/#packages-and-upgrades) into
`target/publish-v211`. To reproduce the upgrade, also place the matching
2.1.0 and 2.1.1 npm files and host wheels together in `target/launch-registry/upgrade`.
Use Python 3.11+, Node 20+, npm, Git, Rust, a C compiler and Twine 7.0.0.
The offline Cargo examples assume dependencies are cached. Use empty
output directories. From PowerShell at the repository root run

```powershell
python -B scripts/check_release.py target/publish-v211/downloads target/publish-v211/release.json docs/results/v2.1.1/hosted.json target/publish-v211/registry.json --check docs/results/v2.1.1/packages.json
python -B scripts/test_package_npm.py -v
python -B scripts/test_package_wheel.py -v
python -B scripts/test_prepare_registry.py -v
$stage = "$PWD\target\launch-registry"
if ((git rev-parse "v2.1.1^{commit}") -ne "48b2e6520eba4cff2086258fd8ef36a97d53e4e4") { throw "Wrong source" }
New-Item -ItemType Directory -Path "$stage\tag" | Out-Null
git archive --format=tar --output="$stage\source.tar" v2.1.1
tar -xf "$stage\source.tar" -C "$stage\tag"
$env:CARGO_TARGET_DIR = "$stage\cargo"
cargo package --locked --offline --manifest-path "$stage\tag\Cargo.toml"
cargo install --locked --offline --debug --path "$stage\cargo\package\dashdom-2.1.1" --root "$stage\consumer"
python -B scripts/check_v1_contract.py "$stage\consumer\bin\dashdom.exe"
cargo publish --dry-run --locked --registry crates-io --manifest-path "$stage\tag\Cargo.toml"
python -B scripts/prepare_registry.py target/publish-v211/downloads "$stage\cargo\package\dashdom-2.1.1.crate" "$stage\review"
winget validate --manifest .\docs\winget\DattaDhebe.DashDOM\2.1.1
npm.cmd publish --dry-run --offline --ignore-scripts --no-audit --cache "$stage\npm-cache" --json ./target/publish-v211/downloads/dashdom-2.1.1.tgz
python -m twine check --strict "$stage/review/candidates/*.whl"
python -B scripts/check_installed_sdk.py --published "$stage/upgrade" --record docs/results/v2.1.1/packages.json --previous-record docs/results/v2.1.0/packages.json
python -B scripts/check_installed_sdk.py --published "$stage/review/candidates" --record "$stage/review/candidates.json"
```

This machine used `cargo +stable-x86_64-pc-windows-gnu` and the repository's
local Zig compiler wrappers. Both SDK invocations added
`--uv target/tooling/uv/uv-0.14.0.data/scripts/uv.exe` for embedded Python.
An ordinary Python installation uses a temporary virtual environment.
The checker writes a fresh review directory, verifies each wheel tag,
SDK, binary, license, notice and RECORD, and checks the crate source and
lockfile. `SHA256SUMS-review` covers the review contents. The local
`candidates.json` file is an input for the SDK checker only.

For a separate v2.1.1 npm rebuild, use the verified downloads and
`$stage` from above. Keep the original tarball outside the build folder.
To include the TypeScript check in `test_package_npm.py`, set
`DASHDOM_TSC` to the local TypeScript 5.9.3 `bin/tsc` path before testing.

```powershell
$source = "target\publish-v211\downloads"
$replay = New-Item -ItemType Directory -Path "$stage\npm-replay" -ErrorAction Stop
Copy-Item "$source\*linux-gnu.tar.gz*", "$source\*apple-darwin.tar.gz*", "$source\*windows-msvc.zip*" -Destination $replay.FullName
New-Item -ItemType Directory -Path "$replay\scripts" | Out-Null
Copy-Item scripts\package_npm.py "$replay\scripts"
git archive --format=tar --output="$replay\inputs.tar" v2.1.1 LICENSE integrations/clients/dashdom.mjs integrations/clients/dashdom.d.mts
tar -xf "$replay\inputs.tar" -C $replay.FullName
python -B "$replay\scripts\package_npm.py" $replay.FullName 2.1.1
$hash = (Get-FileHash "$replay\dashdom-2.1.1.tgz" -Algorithm SHA256).Hash
if ($hash -ne "1f9223008aaa97b013d3b60053319d5dcaa244e8f0f5bd2eebf40678d507550a") { throw "Unexpected npm archive" }
```

## Maintainer release procedure

1. Verify ownership or the authorized first publisher for each name in
   the intended registry account. Check the exact version is unpublished.
   Stop on a conflict. Obtain explicit per-registry release authorization.
2. Repeat the checks above in a trusted build environment. Verify [GitHub
   provenance](../../../DEVELOPMENT.md#check-the-published-downloads)
   for the originals. Record and attest the final candidate digests
   separately. Confirm clean installs for the intended platform matrix.
3. **Only after approval**, use the following per-channel instructions.
   Use an isolated trusted publishing environment with no credentials
   in command arguments or logs. Never replace existing release files.

| Channel | Authorized operation | Independent post-publication check |
| --- | --- | --- |
| [npm](https://docs.npmjs.com/cli/v11/commands/npm-publish/) | From `review/candidates` publish just `dashdom-2.1.1.tgz` with `npm publish --ignore-scripts --access public ./dashdom-2.1.1.tgz`. | Compare `npm view dashdom@2.1.1 dist.integrity` with the dry run, then install `npm install --ignore-scripts dashdom@2.1.1` in an empty project. |
| [PyPI](https://twine.readthedocs.io/en/stable/) | From `review/candidates` use `python -m twine upload "dashdom-2.1.1-*.whl"` for the five reviewed wheels. | Check all five PyPI SHA-256 entries against `candidates.json`. Install `python -m pip install --only-binary=:all: dashdom==2.1.1` in a new environment per platform. |
| [crates.io](https://doc.rust-lang.org/cargo/commands/cargo-publish.html) | In the clean tagged source run `cargo publish --locked --dry-run --registry crates-io`. Review its generated crate. Run the same command without `--dry-run` only after approval. | Verify the registry's archive digest and source, then run `cargo install --locked --version =2.1.1 dashdom` with a new install prefix. |
| [WinGet](https://learn.microsoft.com/en-us/windows/package-manager/package/) | Submit only `review/manifests/d/DattaDhebe/DashDOM/2.1.1/*.yaml` for review in `microsoft/winget-pkgs`. Wait for acceptance and indexing. | Check `winget show --id DattaDhebe.DashDOM --exact --source winget`, verify the ZIP URL and digest, then test an isolated install. |

4. For every consumer check `dashdom --version`, the [scripted extraction](../../../INSTALL.md#run-the-executable)
   and [both MCP profiles](../installs/). Record the source URL, digest,
   platform, result and uninstall or upgrade behavior. Update public
   installation instructions only for verified versions and channels.
