# Install DashDOM with a package manager

Choose a download in [English](https://dattadhebe.github.io/dashdom/install.html)
or [Spanish](https://dattadhebe.github.io/dashdom/install.html?lang=es).
These instructions target the [v2.2.0 release](https://github.com/DattaDhebe/dashdom/releases/tag/v2.2.0).
Check that the file and its matching checksum are present in the same
release before installing. Both Linux executables need
glibc 2.35 or newer. The Homebrew tap and Scoop bucket live in this repository.
The CLI runs without Chrome, a model account or an API key.
For the shortest path use the [native ZIP or tar.gz instructions](INSTALL.md#run-the-executable).
The [v2.2.0 installer workflow](https://github.com/DattaDhebe/dashdom/actions/runs/53285836976)
built and checked native Python wheels on Windows x64 and both x64 and ARM64
runners for Linux and macOS. The [example GitHub Action](../examples/action-consumer/)
still pins its verified v2.1.1 binary; upgrading that action has separate checks.
The saved native runner results are in the
[historical install verification record](results/launch/installs/README.md).

**Package availability, 2 January 2027.** The npm, PyPI and crates.io
lookups for `dashdom` returned HTTP 404. WinGet found no exact catalog
match for `DattaDhebe.DashDOM`. Use GitHub release files, the local
manifests or the Git tag below. The [package audit and release procedure](results/launch/packages/)
track those checks, the unsigned PyPI candidates and pending ownership review.

| Environment | Install method | Build requirements |
| --- | --- | --- |
| Local MCP host | [Import the MCP bundle](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0.mcpb) or [configure stdio](CLIENTS.md) | None |
| macOS or Linux with glibc | [Homebrew](#homebrew) | Homebrew and Git |
| Windows x64 | [Scoop](#scoop) or [local WinGet manifests](#winget) | Scoop and Git or WinGet |
| Debian, Ubuntu or RPM systems | [Linux packages](#linux-packages) | apt or dnf |
| Node.js | [npm release archive](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0.tgz) with [installation steps](INSTALL.md#verify-the-download) | npm |
| Linux container | [Docker](#docker) | Docker |
| Python environment | [Prebuilt CLI via uv or pip](#python) | uv or Python 3 with a recent pip |
| Rust | [Cargo from the Git tag](#cargo) | Git, stable Rust, Cargo and a C compiler |

## npm

Download the [v2.2.0 archive](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0.tgz)
and [verify the checksum](INSTALL.md#verify-the-download). From a new
Node.js project, install locally with no lifecycle scripts.

```sh
npm install --offline --ignore-scripts --no-audit --no-fund ./dashdom-2.2.0.tgz
npm exec --offline -- dashdom --version
```

The package includes the [Node client](../integrations/clients/) and
chooses the executable at runtime. Linux with glibc and macOS support x64
and ARM64. Windows uses x64. For a global CLI add `-g` to the install
command and run `dashdom --version`.

## Homebrew

Install the [formula](../Formula/dashdom.rb) from this project's tap on
Apple silicon, Intel Mac or Linux x64 or ARM64 with glibc.

```sh
brew tap dattadhebe/dashdom https://github.com/DattaDhebe/dashdom.git
brew install dattadhebe/dashdom/dashdom
dashdom --version
```

## Scoop

Install the Windows x64 executable from the [project bucket](../bucket/dashdom.json).

```powershell
scoop bucket add dashdom https://github.com/DattaDhebe/dashdom.git
scoop install dashdom/dashdom
dashdom --version
```

## WinGet

Download the [manifest ZIP](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-winget.zip)
and check it against [SHA256SUMS-installers](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/SHA256SUMS-installers).
Extract the three files into a folder named `dashdom-manifest`. On systems
that allow local manifests, use PowerShell from its parent directory.

```powershell
winget validate --manifest .\dashdom-manifest
winget install --manifest .\dashdom-manifest
```

This uses the project's [local manifests](https://github.com/DattaDhebe/dashdom/tree/main/docs/winget/DattaDhebe.DashDOM/2.2.0).
The WinGet community catalog requires a separate submission.

## Linux packages

Download the file for your system and check its SHA-256 against
[SHA256SUMS-installers](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/SHA256SUMS-installers).
Use the command in the directory containing that file.

| System | x64 | ARM64 | Install |
| --- | --- | --- | --- |
| Debian or Ubuntu | [amd64](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom_2.2.0-1_amd64.deb) | [arm64](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom_2.2.0-1_arm64.deb) | `sudo apt install ./dashdom_2.2.0-1_$(dpkg --print-architecture).deb` |
| Fedora or compatible RPM systems | [x86_64](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-1.x86_64.rpm) | [aarch64](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-1.aarch64.rpm) | `sudo dnf install ./dashdom-2.2.0-1.$(uname -m).rpm` |

## Docker

Use the [container package](https://github.com/DattaDhebe/dashdom/pkgs/container/dashdom)
on Linux x64 or ARM64. Check that the `2.2.0` tag is available before
pulling it. Docker selects the architecture.

```sh
docker run --rm ghcr.io/dattadhebe/dashdom:2.2.0 --version
docker run --rm ghcr.io/dattadhebe/dashdom:2.2.0 navigate https://example.com/ --no-js --extract title
```

For offline use, download the [x64](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-docker-linux-amd64.tar.gz)
or [ARM64](https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-docker-linux-arm64.tar.gz)
image and its matching `.sha256` file from the release. After verification,
use `docker load -i FILE`. The saved image tag ends in `:2.2.0-amd64`
or `:2.2.0-arm64`. Use that tag in place of `:2.2.0` when offline.

Alternatively, use a checkout whose [Dockerfile](../Dockerfile) pins
the v2.2.0 Linux archives. From the repository root, build with BuildKit.
Docker selects a native archive and verifies its pinned SHA-256.

```sh
docker build -t dashdom:2.2.0 .
docker run --rm dashdom:2.2.0 --version
```

To connect a local MCP client, set its command to `docker` with these
arguments. The container runs as a non-root user. Leave standard input
open with `-i` and omit the pseudo-terminal so stdout carries JSON only.

```json
["run", "--rm", "-i", "ghcr.io/dattadhebe/dashdom:2.2.0", "mcp"]
```

## Python

Check the [wheel page](https://dattadhebe.github.io/dashdom/wheels/) for
the v2.2.0 wheel and SHA-256 hash for your platform. Choose one command.
Use a virtual environment with pip. The wheel installs the native CLI.
It also includes the [Python client](../integrations/clients/).
Use a virtual environment for imports. A standalone tool installation
provides the command on PATH.
For the optional Python workers and Playwright adapter, use the
[matching source archive](INSTALL.md#optional-python-integrations).

```sh
uv tool install --no-index --find-links https://dattadhebe.github.io/dashdom/wheels/ dashdom==2.2.0
```

```sh
python -m pip install --no-index --find-links https://dattadhebe.github.io/dashdom/wheels/ dashdom==2.2.0
```

### Build from source

The [Python build](../pyproject.toml) compiles the native CLI from the
release tag using Maturin. Choose one of the two commands.
Use a virtual environment for pip. On Windows, include the Visual C++
Build Tools and the Windows SDK when using MSVC.

```sh
uv tool install git+https://github.com/DattaDhebe/dashdom.git@v2.2.0
```

```sh
python -m pip install git+https://github.com/DattaDhebe/dashdom.git@v2.2.0
```

The installed command is `dashdom`. Run `dashdom --version` and use
`dashdom mcp` as a subprocess, or run `dashdom navigate` and read JSON.
To pin an exact revision, replace `@v2.2.0` with `@<full-commit-sha>`.

## Cargo

Build the native executable from the v2.2.0 tag and its lockfile.

```sh
cargo install --locked --git https://github.com/DattaDhebe/dashdom --tag v2.2.0 dashdom
```

## Upgrade and uninstall

Exit running MCP sessions before changing the executable. Review the
[migration notes](MIGRATION.md) and verify each new download first.
Keep upgrades in the same project, environment or installation scope.

| Package | Upgrade | Remove |
| --- | --- | --- |
| npm | Repeat the local install with the new archive. Preserve `-g` for global installs. | `npm uninstall dashdom` or `npm uninstall -g dashdom` |
| Python wheel | Add `--upgrade` to the pip command and change the version pin. For uv tools use `uv tool install --reinstall` with the new release and same wheel source. | `python -m pip uninstall dashdom` or `uv tool uninstall dashdom` |
| Cargo | Repeat the locked install with the new Git tag. | `cargo uninstall dashdom` |
| WinGet | Validate the new manifest folder and run `winget upgrade --manifest .\dashdom-manifest` where local manifests are enabled. | `winget uninstall --id DattaDhebe.DashDOM --exact` |

Review project MCP entries separately when removing or moving an executable.
After an upgrade restart the host and confirm the version and tool list.

## After installation

Check that `dashdom --version` prints `dashdom 2.2.0`. The
[first extraction](INSTALL.md#run-the-executable) uses the executable in
the current directory. With a package manager, run `dashdom` from PATH.
Preview project setup with `dashdom setup --agent codex --current-exe`
for the static Reader. Add `--access browser` to preview JavaScript
and actions. Only append `--apply` after [reviewing the chosen configuration](INSTALL.md#connect-your-agent).
For manual stdio setup, use `dashdom mcp --access reader` for one
static read tool. `dashdom mcp --access browser` or bare `dashdom mcp`
starts the full server. The full server
exposes [22 tools](SPEC.md#mcp-contract), including `dashdom_interact`.
Hosts restricted to remote HTTP servers need a separate local process
runner. See the [installation guide](INSTALL.md#compatibility-and-safety)
for browser limitations and the network policy.
