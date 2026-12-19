param(
    [Parameter(Mandatory=$true)][string]$Version,
    [Parameter(Mandatory=$true)][string]$PackDir,
    [Parameter(Mandatory=$true)][string]$OutputDir,
    [switch]$ValidationOnly
)
$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw 'Expected stable SemVer' }
$PackDir = (Resolve-Path -LiteralPath $PackDir).Path
if (-not (Test-Path -LiteralPath (Join-Path $PackDir 'RumbleJapanese.exe') -PathType Leaf)) { throw 'Missing executable' }
if (Test-Path -LiteralPath $OutputDir) { throw 'Output directory must not exist' }
dotnet tool install vpk --tool-path "$env:RUNNER_TEMP/vpk-1.2.161" --version 1.2.161
if ($LASTEXITCODE -ne 0) { throw 'vpk installation failed' }
& "$env:RUNNER_TEMP/vpk-1.2.161/vpk.exe" pack --runtime win-x64 --packId xmeta.RumbleJapanese --packVersion $Version --packDir $PackDir --mainExe RumbleJapanese.exe --packTitle 'Rumble Japanese' --outputDir $OutputDir
if ($LASTEXITCODE -ne 0) { throw 'vpk pack failed' }
$files = @(Get-ChildItem -LiteralPath $OutputDir -File)
foreach ($pattern in @('*-Setup.exe','*-full.nupkg','releases.*.json')) {
    if (-not ($files | Where-Object Name -Like $pattern)) { throw "Missing $pattern" }
}
$files | Format-Table Name,Length
foreach ($file in $files) {
    if ($file.Length -le 0) { throw "Empty asset: $($file.Name)" }
    if ($file.Length -ge 2GB) {
        if (-not $ValidationOnly) { throw "Invalid GitHub asset size: $($file.Name) $($file.Length)" }
        Write-Warning "NOT PUBLISHABLE to GitHub Releases: $($file.Name) $($file.Length)"
    }
}
$files | Sort-Object Name | ForEach-Object {
    "$((Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant())  $($_.Name)"
} | Set-Content -LiteralPath (Join-Path $OutputDir 'SHA256SUMS.txt') -Encoding ascii
