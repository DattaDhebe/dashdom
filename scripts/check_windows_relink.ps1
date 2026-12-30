# CI only. Relink the same release binary, retaining the existing dependency cache.
$ErrorActionPreference = "Stop"
$triple = $env:CARGO_BUILD_TARGET
if ($triple -notin @("x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc")) {
    throw 'Set an explicit Windows MSVC build target'
}
$exe = "target/$triple/release/dashdom.exe"
$original = Get-Item -LiteralPath $exe
$firstWrite = $original.LastWriteTimeUtc
$first = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
$source = Get-Item -LiteralPath "src/main.rs"
$previousWrite = $source.LastWriteTimeUtc
try {
    # Move the input mtime across a second boundary. Check that Cargo produced a new file.
    Start-Sleep -Seconds 2
    $source.LastWriteTimeUtc = [DateTime]::UtcNow
    cargo build --locked --offline --release
    if ($LASTEXITCODE -ne 0) { throw 'Windows relink failed' }
    if ((Get-Item -LiteralPath $exe).LastWriteTimeUtc -le $firstWrite) {
        throw 'Cargo did not relink the executable'
    }
    $second = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    Write-Output "Windows relink $triple $first $second"
    if ($first -ne $second) { throw 'Release executable differs after relinking' }
} finally {
    $source.LastWriteTimeUtc = $previousWrite
}
