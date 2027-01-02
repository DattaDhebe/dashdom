# Find a train in native Windows PowerShell

Use one Windows x64 executable to read a value calculated by JavaScript.
This walkthrough uses DashDOM v2.1.1 with the fictional DashDOM timetable.
It runs locally without WSL, Chrome, a model account or an API key.
The page request goes to the public DashDOM site.

## Verify and unpack the ZIP

Download [dashdom-2.1.1-x86_64-pc-windows-msvc.zip](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-x86_64-pc-windows-msvc.zip)
from the [GitHub release](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1).
Open PowerShell in the download directory. Compare the expected digest
below with the [published checksums](https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/SHA256SUMS).
Run the block together. It stops on a mismatch or an existing directory.

```powershell
$zip = '.\dashdom-2.1.1-x86_64-pc-windows-msvc.zip'
$expected = '23afd7fb3541a8b17a802e44cbde14914d7634f8bdd7d8ca31201cc9029d0fe5'
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) {
    throw 'ZIP checksum mismatch'
}
$folder = '.\dashdom-2.1.1'
if (Test-Path -LiteralPath $folder) { throw 'Choose a new extraction folder' }
Expand-Archive -LiteralPath $zip -DestinationPath $folder -ErrorAction Stop
Set-Location -LiteralPath $folder
.\dashdom.exe --version
```

Expect `dashdom 2.1.1`. The `.\` prefix selects the program in the
extracted folder. No change to your PATH or PowerShell execution policy
is needed. Keep this PowerShell window open.

## Ask for the first accessible departure with bike space

Run the same query twice. Single quotes keep both features in the URL.

```powershell
$url = 'https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free'
.\dashdom.exe navigate $url --markdown --no-js
.\dashdom.exe navigate $url --markdown
```

Find the `## Results` line in each response. The first shows
`Loading timetable…`. In the second, the page script chooses
`G24 · 08:15 → 08:45 · Platform 3`. DashDOM can make this selection
without drawing the page. Use a graphical browser when you need to
inspect layout or take a screenshot.

## Check the value in a script

Read just the `#result` element and validate a single exact answer.
The encoding setting lets PowerShell decode the program's UTF-8 output,
including the arrow between the two times.

```powershell
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$json = .\dashdom.exe navigate $url --extract '#result'
if ($LASTEXITCODE -ne 0) { throw 'Navigation failed' }
$result = ($json | ConvertFrom-Json).elements
if ($result.Count -ne 1 -or $result[0].text -cne 'G24 · 08:15 → 08:45 · Platform 3') {
    throw 'Unexpected train result'
}
$result[0].text
```

If navigation fails, confirm the [timetable](https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free)
is reachable. Keep the default network restrictions. For a network-free
check, use the [offline fixture](../CONTRIBUTING.md) from a checkout.

This walkthrough was tested on Windows 11 x64 on 1 January 2027. The
[recorded CLI and MCP responses](results/launch/train/windows-x64.json)
include the exact release and executable hashes. See
[why both reads matter](TRAIN_RESULT.md) or [connect an agent](agents.html).
