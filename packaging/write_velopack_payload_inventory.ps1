#Requires -Version 7.0
param(
    [Parameter(Mandatory)][string] $AppPath,
    [Parameter(Mandatory)][ValidateSet('cpu','cu128')][string] $Variant,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string] $Commit,
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+$')][string] $Version,
    [Parameter(Mandatory)][string] $Output
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/velopack_payload_inventory.ps1"

# Generate this from the approved, final candidate payload, not an install.
$data = [ordered]@{ schema=1; variant=$Variant; commit=$Commit; version=$Version
    files=@(Get-VelopackPayloadFiles -AppPath $AppPath -Variant $Variant | Sort-Object -Property { $_.path }) }
$json = ConvertTo-Json -InputObject $data -Depth 4
$stream = [IO.File]::Open($Output, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
try {
    $writer = [IO.StreamWriter]::new($stream, [Text.UTF8Encoding]::new($false))
    try { $writer.WriteLine($json) } finally { $writer.Dispose() }
} finally { $stream.Dispose() }
Get-FileHash -LiteralPath $Output -Algorithm SHA256
