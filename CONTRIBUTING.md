# Contributing to DashDOM

Start with one page and one answer. A small example often shows whether a
script failed, a selector matched the wrong element or the agent received an
incomplete preview.

## Report a browser problem

For a security concern, private page or possible data leak, follow
[SECURITY.md](SECURITY.md) before posting. Keep credentials, authorization
headers, cookies, private addresses, personal information and saved sessions
out of public reports. Replace real data with fictional values.

Use **Reproduce a browser problem** in the
[issue picker](https://github.com/DattaDhebe/dashdom/issues/new/choose)
when available. The [form](.github/ISSUE_TEMPLATE/reproduction.yml) also
works as a checklist for a plain issue.

1. Give the output of `dashdom --version` or a source commit, plus the
   operating system and architecture.
2. Include the exact command or ordered MCP calls, relevant flags and the
   client version.
3. Show the expected value, how you checked it and the shortest observed
   output. Include an error code if one was returned.
4. Reduce the page to standalone HTML with fake data. An external site can
   change before someone investigates.

## Reproduce a regression offline

With a checkout, Python 3.11+ and a [verified executable](docs/INSTALL.md),
run from the repository root. Replace the executable path with yours.

```sh
python -B scripts/check_home.py --dashdom ./target/release/dashdom
```

On Windows with the ZIP extracted into `dashdom-2.1.1` in this checkout,
run `python -B scripts/check_home.py --dashdom .\dashdom-2.1.1\dashdom.exe`.
This test needs no public network, Playwright or model account. A temporary
loopback server serves the [timetable](docs/routes.html) and its
[script](docs/routes.js). The test restricts DashDOM to that origin.

With scripts off, both the original `#result` and the Markdown must contain
`Loading timetable…`. With scripts on, they must contain exactly
`G24 · 08:15 → 08:45 · Platform 3` as the result. The test checks the CLI
and reads both views from a single MCP navigation per mode. A missing
Markdown line fails even when extraction succeeded. See
[how this regression happened](docs/TRAIN_RESULT.md) or follow the
[native Windows walkthrough](docs/WINDOWS_TRAIN.md).

## Make a change

The [starter issue drafts](docs/STARTER_ISSUES.md) include small fixtures,
observed values and acceptance commands. Check for existing work before
choosing one. Keep the reproduction in the patch. Show the failing result
before the fix and the passing result after it.

Use stable Rust with rustfmt and Clippy. See the [build guide](docs/DEVELOPMENT.md)
and [CI checks](.github/workflows/ci.yml) for the relevant platform and client.

```sh
cargo fmt --all -- --check
cargo clippy --locked --all-targets --all-features -- -D warnings
cargo test --locked --all-targets
cargo build --locked --release
python -B scripts/check_contributing.py
python -B scripts/check_integrations.py
```

For a form change, add `--form` to `scripts/check_contributing.py` with
PyYAML installed. This checks the YAML and required fields locally.
Review the [GitHub issue form syntax](https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms)
before editing the template.

Describe the behavior, supported platforms and tests you actually ran in
the pull request. Call out untested paths. Preserve the [CLI and MCP
contracts](docs/STABILITY.md), network defaults and redaction. Keep new
measurements separate from historical evidence. Contributions use the
project's [MIT license](LICENSE).
