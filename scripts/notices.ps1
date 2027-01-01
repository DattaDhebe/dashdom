# Generate after cargo build so all sources are local. Include build dependencies
# and bundled notices, including nested sources such as quickjs/LICENSE.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Target,
    [Parameter(Mandatory)][string]$OutputPath
)

$ErrorActionPreference = 'Stop'
$json = cargo metadata --locked --offline --format-version 1 --filter-platform $Target
if ($LASTEXITCODE -ne 0) { throw "Cannot read locked dependency sources for $Target" }
$graph = $json | ConvertFrom-Json
$packages = $graph.packages | Where-Object { $_.id -ne $graph.resolve.root } |
    Sort-Object -Property name, version -Culture en-US
$texts = [ordered]@{}
$report = [Text.StringBuilder]::new()
[void]$report.AppendLine("Dashdom third-party notices for $Target")
[void]$report.AppendLine('Locked crates, including build dependencies. The numbers identify exact texts below.')
[void]$report.AppendLine('The source links provide the corresponding crate archives.')
[void]$report.AppendLine()
[void]$report.AppendLine("Gregorian date patterns and names derived from Unicode CLDR 48 via ICU 78.3")
[void]$report.AppendLine([IO.File]::ReadAllText((Join-Path $PSScriptRoot '../src/script/CLDR-LICENSE.txt')))
foreach ($pkg in $packages) {
    $name = $pkg.name
    $version = $pkg.version
    $dir = Split-Path -Parent $pkg.manifest_path
    $declared = if ($pkg.license_file) { Split-Path -Leaf $pkg.license_file }
    $license = if ($pkg.license) { $pkg.license } else { $declared }
    [void]$report.AppendLine()
    [void]$report.AppendLine("$name $version  ($license)")
    [void]$report.AppendLine("https://crates.io/api/v1/crates/$name/$version/download")
    $files = Get-ChildItem -LiteralPath $dir -File -Recurse |
        Where-Object { $_.Name -match '^(licen[sc]e|unlicense|copying|copyright|notices?)([._-]|$)' -or $_.Name -eq $declared } |
        Sort-Object -Property FullName -Culture en-US
    if (!$files) {
        # These published crates omit standalone files. Their respective
        # workspace or standard license text is present elsewhere in the graph.
        $note = switch ($name) {
            'rquickjs-core' { 'See the rquickjs workspace MIT license under rquickjs.' }
            'selectors' { 'See the MPL-2.0 text under cssparser.' }
            default { 'No separate notice file in this crate. See source above.' }
        }
        [void]$report.AppendLine("  $note")
    }
    foreach ($file in $files) {
        $digest = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
        if (!$texts.Contains($digest)) {
            $texts[$digest] = @{ Number = $texts.Count + 1; Text = [IO.File]::ReadAllText($file.FullName) }
        }
        $relative = $file.FullName.Substring($dir.Length + 1).Replace('\', '/')
        [void]$report.AppendLine("  [$($texts[$digest].Number)] $relative")
    }
}
foreach ($entry in $texts.Values) {
    [void]$report.AppendLine()
    [void]$report.AppendLine("=== [$($entry.Number)] ===")
    [void]$report.AppendLine($entry.Text)
}
[IO.File]::WriteAllText($OutputPath, $report.ToString().Replace("`r`n", "`n"), [Text.UTF8Encoding]::new($false))
