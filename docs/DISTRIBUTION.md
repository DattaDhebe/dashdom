# Install DashDOM with a package manager

The [GitHub release](https://github.com/DattaDhebe/dashdom/releases/tag/v0.1.0)
hosts the prebuilt binaries, npm tarball and MCP bundle. Both Linux
executables reference glibc 2.35. The Homebrew tap
and Scoop bucket live in this repository. The Dockerfile uses the same
Linux binaries. These methods work without a DashDOM account.

| Environment | Install method | Build requirements |
| --- | --- | --- |
| Local MCP host | [Import the MCP bundle](https://github.com/DattaDhebe/dashdom/releases/download/v0.1.0/dashdom-0.1.0.mcpb) or [configure stdio](CLIENTS.md) | None |
| macOS or Linux with glibc | [Homebrew](#homebrew) | Homebrew and Git |
| Windows x64 | [Scoop](#scoop) | Scoop and Git |
| Node.js | [npm from GitHub Releases](../README.md#install) | npm |
| Linux container | [Docker](#docker) | Docker with BuildKit |
| Python environment | [uv or pip](#python) | Git, stable Rust, Cargo and a C compiler |
| Rust | [Cargo from the Git tag](../README.md#install) | Git, stable Rust, Cargo and a C compiler |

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

## Docker

Build the [image](../Dockerfile) locally on Linux x64 or ARM64. Docker
chooses the native archive and verifies it against its pinned SHA-256.

```sh
docker build -t dashdom:0.1.0 https://github.com/DattaDhebe/dashdom.git
docker run --rm dashdom:0.1.0 --version
docker run --rm dashdom:0.1.0 navigate https://example.com/ --no-js --extract title
```

To connect a local MCP client, set its command to `docker` with these
arguments. The container runs as a non-root user. Leave standard input
open with `-i` and omit the pseudo-terminal so stdout carries JSON only.

```json
["run", "--rm", "-i", "dashdom:0.1.0", "mcp"]
```

## Python

The [Python build](../pyproject.toml) compiles the native CLI from the
current default branch using Maturin. Choose one of the two commands.
Use a virtual environment for pip. On Windows, include the Visual C++
Build Tools and the Windows SDK when using MSVC.

```sh
uv tool install git+https://github.com/DattaDhebe/dashdom.git
```

```sh
python -m pip install git+https://github.com/DattaDhebe/dashdom.git
```

The installed command is `dashdom`. Run `dashdom --version` and use
`dashdom mcp` as a subprocess, or run `dashdom navigate` and read JSON.
For reproducible source builds, append `@<full-commit-sha>` to the Git URL
using a revision that includes `pyproject.toml`.

## After installation

[Connect your agent](CLIENTS.md) and check for `dashdom_navigate`.
Hosts restricted to remote HTTP servers need a separate local process
runner. See the [installation guide](INSTALL.md#compatibility-and-safety)
for browser limitations and the network policy.
