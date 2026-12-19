#Requires -Version 7.0
param(
    [Parameter(Mandatory)][string] $SetupPath,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string] $ExpectedSha256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{40}$')][string] $ExpectedSignerThumbprint,
    [Parameter(Mandatory)][string] $PayloadInventory,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string] $ExpectedPayloadInventorySha256,
    [Parameter(Mandatory)][ValidateSet('cpu','cu128')][string] $ExpectedVariant,
    [switch] $PreflightOnly
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/velopack_payload_inventory.ps1"

$setup = Get-Item -LiteralPath $SetupPath
$hash = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash
if ($hash -ne $ExpectedSha256) { throw 'Setup SHA-256 does not match the release candidate' }
$signature = Get-AuthenticodeSignature -LiteralPath $setup.FullName
if ($signature.Status -ne 'Valid') { throw "Setup signature is not valid: $($signature.Status)" }
if ($signature.SignerCertificate.Thumbprint -ne $ExpectedSignerThumbprint) { throw 'Setup signer does not match the approved certificate' }
$zone = Get-Content -LiteralPath $setup.FullName -Stream Zone.Identifier -Raw
if ($zone -notmatch '(?m)^ZoneId=3\r?$') { throw 'Setup is missing Internet-zone metadata' }
Write-Host "Setup SHA-256: $hash"
Write-Host "Setup signer: $($signature.SignerCertificate.Subject)"
$inventory = Read-VelopackPayloadInventory -Path $PayloadInventory -ExpectedSha256 $ExpectedPayloadInventorySha256 -Variant $ExpectedVariant
Write-Host "Candidate inventory SHA-256: $ExpectedPayloadInventorySha256; variant=$ExpectedVariant; commit=$($inventory.commit)"
if ($PreflightOnly) { return }

$exe = Join-Path $env:LOCALAPPDATA 'xmeta.RumbleJapanese/current/RumbleJapanese.exe'
$dll = Join-Path (Split-Path -Parent $exe) '_internal/pythonnet/runtime/Python.Runtime.dll'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Installed executable missing' }
$matched = Assert-VelopackPayloadFiles -AppPath (Split-Path -Parent $exe) -Inventory $inventory
if (-not (Test-Path -LiteralPath $dll -PathType Leaf)) { throw 'Installed CLR DLL missing' }
# Read the list of streams, so an access error is not treated as a missing stream.
if (Get-Item -LiteralPath $dll -Stream '*' | Where-Object Stream -eq 'Zone.Identifier') {
    throw 'Installed CLR DLL inherited MOTW'
}

function Invoke-InstalledCheck {
    param([string] $Mode)
    $report = Join-Path $temp.FullName "$($Mode.TrimStart('-')).json"
    $p = Start-Process -FilePath $exe -ArgumentList @($Mode, ('"' + $report + '"')) -PassThru
    try {
        if (-not $p.WaitForExit(120000)) {
            try { $p.Kill($true) } catch { Write-Warning "Probe cleanup incomplete: $_" }
            throw "Installed check timed out: $Mode"
        }
        if ($p.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $report -PathType Leaf)) {
            throw "Installed check failed: $Mode (exit $($p.ExitCode))"
        }
        return Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
    } finally {
        $p.Dispose()
    }
}

$temp = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
try {
    $runtime = Invoke-InstalledCheck '--verify-runtime'
    if (-not $runtime.ok -or -not $runtime.frozen -or -not $runtime.windows_gui_runtime) {
        throw 'Installed GUI runtime failed'
    }
    Assert-VelopackRuntimeVariant -Report $runtime -Variant $ExpectedVariant
    $lifecycle = Invoke-InstalledCheck '--verify-lifecycle'
    if (-not $lifecycle.ok -or -not $lifecycle.frozen) { throw 'Installed SDK lifecycle failed' }
    [ordered]@{
        setup_sha256 = $hash
        signer = $signature.SignerCertificate.Subject
        signer_thumbprint = $signature.SignerCertificate.Thumbprint
        payload_inventory_sha256 = $ExpectedPayloadInventorySha256
        commit = $inventory.commit
        version = $inventory.version
        variant = $ExpectedVariant
        matched_payload = $matched
        windows_version = [Environment]::OSVersion.VersionString
        runtime = $runtime
        lifecycle = $lifecycle
    } | ConvertTo-Json -Depth 8
} finally {
    Remove-Item -LiteralPath $temp.FullName -Recurse -Force
}
