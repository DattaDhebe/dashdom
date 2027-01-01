# Check a computed value in GitHub Actions

The [development action](../../action.yml) installs the checksum-pinned
**DashDOM v2.1.1** executable. It serves one local page, runs its inline
scripts and asserts that a unique CSS match has the expected extracted
text. The [board](board.html) starts with `Loading`. The script reads the
train object to produce `G24 on platform 3`.

## Use a separate repository

1. Copy `board.html` and [the workflow](.github/workflows/board.yml)
   into another repository at those same relative paths. Include the
   hidden `.github` directory.
2. Set the consumer's `DASHDOM_ACTION_SHA` repository variable to the
   tested action revision `c93d8f22d0503db36e7159f77d63fa19e0a1cd90`.
   The v2.1.1 tag predates this action. The workflow checks out that pinned
   implementation under `vendor/dashdom` with read-only permissions.
3. Run **Check a local departure board** manually. The final step checks
   both outputs and the installed executable. A reviewed action can also
   be used directly as `DattaDhebe/dashdom@FULL_ACTION_COMMIT_SHA`.

The [hosted consumer](https://github.com/DattaDhebe/dashdom/actions/runs/53204738666/job/164759703862)
checked out this exact SHA under `vendor/dashdom` on Linux x64 and ran
the board from the workspace root. Both outputs and the executable on
PATH passed. See the [verified environments and offline
consumer commands](../../docs/results/launch/installs/). This example
requires a hosted runner with Bash and access to GitHub Releases. The
action provisions Python 3.13 for the installer.

| Input | Contract |
| --- | --- |
| `file` | Required workspace-relative `.html` or `.htm` file, at most 240 characters and 256 KiB. Use simple names and forward slashes. |
| `selector` | Required CSS selector, 1–256 printable characters. Exactly one match must exist. |
| `expected` | Required exact extracted text, 1–512 printable characters. Comparison is case-sensitive. |
| `timeout-seconds` | Extraction deadline from 1 to 30 seconds. Defaults to 10. Download socket timeout is 30 seconds. The example job is limited to five minutes. |
| `sha256` | Optional extra 64-digit hexadecimal archive checksum for the chosen platform. It must agree with the [built-in release pins](../../docs/results/v2.1.1/packages.json). |

On success, `version` returns `2.1.1` and `matches` returns `1`.
The executable is on PATH for the rest of the job. Failed checks set
neither output. Verify the digest for the runner architecture if the
archive check fails. For missing or multiple matches, inspect the local
page and narrow the selector. For a timeout, check the inline script
before raising the limit.

Use only reviewed, self-contained HTML. No URL input, external page
assets or secrets are needed. The private-network flag is paired with a
single, temporary loopback origin. The action runs with no shell around
the executable and does not log the selector, page text or expected value.
GitHub can display workflow inputs, so never put secrets in them. The
standard binary has [no OS sandbox](../../SECURITY.md). Avoid untrusted
pull request content or a privileged workflow.
