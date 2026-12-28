# Run from the checkout with Windows PowerShell 5.1 or pwsh. The target must
# run natively here. Use -SkipBuild only after a matching locked release build.
[CmdletBinding()]
param(
    [string]$Target = $env:CARGO_BUILD_TARGET,
    [string]$CodexArchive,
    [string]$DistDirectory,
    [switch]$CheckMcpSdk,
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'

function Invoke-PackageCargo {
    # Windows PowerShell 5 treats redirected progress on stderr as errors.
    # Cargo's exit code determines whether a build or test succeeded.
    if ($PSVersionTable.PSVersion.Major -eq 5) { $ErrorActionPreference = 'Continue' }
    cargo @args
    if ($LASTEXITCODE -ne 0) { throw "cargo $args failed with exit code $LASTEXITCODE" }
}

$root = Split-Path -Parent $PSScriptRoot
$previousBinary = $env:DASHDOM_TEST_BIN
$tempPath = Join-Path ([IO.Path]::GetTempPath()) "dashdom-package-$([guid]::NewGuid())"
$stage = $null
if ($CodexArchive) {
    $CodexArchive = (Resolve-Path -LiteralPath $CodexArchive).Path
}
Push-Location -LiteralPath $root
try {
    $metadata = cargo metadata --locked --no-deps --format-version 1
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read locked package metadata' }
    $metadata = $metadata | ConvertFrom-Json
    $version = ($metadata.packages | Where-Object { $_.name -eq 'dashdom' }).version
    $output = $metadata.target_directory
    $targetArgs = @()
    if ($Target) {
        if ($Target -notmatch '^[a-z0-9_]+(-[a-z0-9_]+){2,}$') { throw 'Expected a target triple' }
        $output = Join-Path $output $Target
        $targetArgs = @('--target', $Target)
    } else {
        $Target = (rustc -vV | Where-Object { $_ -like 'host: *' }) -replace '^host: ', ''
        if ($LASTEXITCODE -ne 0 -or !$Target) { throw 'Cannot determine Rust host' }
    }
    if (!$SkipBuild) {
        Invoke-PackageCargo build --locked --release @targetArgs
    }

    $windows = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
    $executable = if ($windows) { 'dashdom.exe' } else { 'dashdom' }
    $extension = if ($windows) { 'zip' } else { 'tar.gz' }
    $release = Join-Path $output 'release'
    $binary = Join-Path $release $executable
    if (!(Test-Path -LiteralPath $binary -PathType Leaf)) { throw "Missing $binary" }

    $stage = New-Item -ItemType Directory -Path $tempPath
    $install = (New-Item -ItemType Directory -Path (Join-Path $stage.FullName 'install')).FullName
    $notices = Join-Path $stage.FullName 'THIRD-PARTY-NOTICES.txt'
    & (Join-Path $PSScriptRoot 'notices.ps1') -Target $Target -OutputPath $notices
    $readme = Join-Path $stage.FullName 'README.md'
    Copy-Item -LiteralPath 'docs/INSTALL.md' -Destination $readme
    $contents = @($binary, 'LICENSE', $readme, $notices)
    $filename = "dashdom-$version-$Target.$extension"
    $archive = Join-Path $stage.FullName $filename
    if ($windows) {
        Compress-Archive -LiteralPath $contents -DestinationPath $archive
        Expand-Archive -LiteralPath $archive -DestinationPath $install
    } else {
        # tar preserves the executable bit on Linux and macOS.
        tar -czf $archive -C $release $executable -C $root LICENSE -C $stage.FullName README.md THIRD-PARTY-NOTICES.txt
        if ($LASTEXITCODE -ne 0) { throw 'Archive creation failed' }
        tar -xzf $archive -C $install
        if ($LASTEXITCODE -ne 0) { throw 'Archive extraction failed' }
    }
    foreach ($item in $contents) {
        $copy = Join-Path $install (Split-Path -Leaf $item)
        if ((Get-FileHash -LiteralPath $copy).Hash -ne (Get-FileHash -LiteralPath $item).Hash) {
            throw "Archive content mismatch for $item"
        }
    }

    $env:DASHDOM_TEST_BIN = Join-Path $install $executable
    $reported = & $env:DASHDOM_TEST_BIN --version
    if ($LASTEXITCODE -ne 0 -or $reported -ne "dashdom $version") {
        throw "Unexpected executable version '$reported'"
    }
    Invoke-PackageCargo test --locked --test mcp_stdio @targetArgs
    if ($CheckMcpSdk) {
        node examples/mcp-client/check.mjs $env:DASHDOM_TEST_BIN
        if ($LASTEXITCODE -ne 0) { throw 'The official MCP client failed to use the extracted browser' }
    }
    if ($CodexArchive) {
        python -B scripts/check_codex.py $env:DASHDOM_TEST_BIN --client-archive $CodexArchive
        if ($LASTEXITCODE -ne 0) { throw 'Codex failed to use the extracted browser' }
    }

    $digest = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText("$archive.sha256", "$digest  $filename`n", [Text.Encoding]::ASCII)
    if (!$DistDirectory) {
        $DistDirectory = Join-Path $metadata.target_directory 'dist'
    }
    $dist = New-Item -ItemType Directory -Force -Path $DistDirectory
    Copy-Item -LiteralPath $archive, "$archive.sha256" -Destination $dist.FullName -Force
    Write-Output "Verified $(Join-Path $dist.FullName $filename) (SHA256 $digest)"
} finally {
    $env:DASHDOM_TEST_BIN = $previousBinary
    Pop-Location
    if ($stage -and $stage.FullName -eq [IO.Path]::GetFullPath($tempPath)) {
        Remove-Item -LiteralPath $stage.FullName -Recurse -Force
    }
}
