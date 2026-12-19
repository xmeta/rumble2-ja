#Requires -Version 7.0
<#
.SYNOPSIS
Records a prepared CPU payload in a new local folder; never builds, signs, or runs it.
.DESCRIPTION
Use a quiescent, trusted workspace. The declared commit/version are labels supplied
by the operator. The reports are checked and hashed as supplied, not bound to the
payload: another payload with the same reports is not verified by this record.
The inventory covers the existing Velopack runtime scope, not packaged assets.
.EXAMPLE
./packaging/write_cpu_candidate_record.ps1 -AppPath ./dist/RumbleJapanese -RuntimeReport ./runtime.json -LifecycleReport ./lifecycle.json -Commit <40-hex> -Version 1.2.3 -OutputDir ./candidate
#>
param(
    [Parameter(Mandatory)][string] $AppPath,
    [Parameter(Mandatory)][string] $RuntimeReport,
    [Parameter(Mandatory)][string] $LifecycleReport,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string] $Commit,
    [Parameter(Mandatory)][ValidatePattern('^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')][string] $Version,
    [Parameter(Mandatory)][string] $OutputDir
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/velopack_payload_inventory.ps1"

function Read-CandidateReport([string] $Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSProvider.Name -ne 'FileSystem' -or $item.PSIsContainer -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Expected ordinary report file' }
    $buffer = [byte[]]::new(65537)
    $stream = [IO.File]::OpenRead($item.FullName)
    try {
        $length = 0
        while ($length -lt $buffer.Length) {
            $read = $stream.Read($buffer, $length, $buffer.Length - $length)
            if ($read -eq 0) { break }
            $length += $read
        }
    } finally { $stream.Dispose() }
    if ($length -eq 0 -or $length -eq $buffer.Length) { throw 'Unexpected report size' }
    $text = [Text.UTF8Encoding]::new($false, $true).GetString($buffer, 0, $length).TrimStart([char]0xfeff)
    $data = ConvertFrom-Json -InputObject $text -AsHashtable -Depth 10
    if ($data -isnot [Collections.IDictionary]) { throw 'Expected report JSON object' }
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $digest = [BitConverter]::ToString($sha.ComputeHash($buffer, 0, $length)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
    return @{ data = $data; sha256 = $digest }
}

function Assert-ReportFlags($Data, [string[]] $Fields) {
    foreach ($key in $Fields) {
        if ($Data[$key] -isnot [bool] -or -not $Data[$key]) { throw "Report requires true: $key" }
    }
}

$runtime = Read-CandidateReport $RuntimeReport
$lifecycle = Read-CandidateReport $LifecycleReport
Assert-ReportFlags $runtime.data @('ok', 'frozen', 'kernels_dependency_data', 'haas_v15_runtime', 'windows_gui_runtime')
if ('torch_cuda_version' -cnotin $runtime.data.Keys -or $null -ne $runtime.data['torch_cuda_version']) {
    throw 'CPU report must explicitly declare null torch_cuda_version'
}
Assert-ReportFlags $lifecycle.data @('ok', 'frozen')

function Assert-OrdinaryDirectoryChain([string] $Path) {
    $directory = [IO.DirectoryInfo]::new($Path)
    while ($null -ne $directory) {
        $item = Get-Item -LiteralPath $directory.FullName -Force
        if ($item.PSProvider.Name -ne 'FileSystem' -or -not $item.PSIsContainer -or
            ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Expected ordinary filesystem directories; linked ancestors are not allowed'
        }
        $directory = $directory.Parent
    }
}

if (($AppPath -split '[/\\]') -contains '..' -or ($OutputDir -split '[/\\]') -contains '..') {
    throw 'Ambiguous parent traversal is not allowed'
}
$root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($AppPath)
$root = [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($root))
Assert-OrdinaryDirectoryChain $root
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDir)
$target = [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($target))
if ($null -ne (Get-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue)) {
    throw 'Output directory must not exist'
}
$parentPath = [IO.Path]::GetDirectoryName($target)
Assert-OrdinaryDirectoryChain $parentPath
$relative = [IO.Path]::GetRelativePath($root, $target)
if (-not [IO.Path]::IsPathRooted($relative) -and $relative -ne '..' -and
    -not $relative.StartsWith('..' + [IO.Path]::DirectorySeparatorChar)) {
    throw 'Output must be outside the frozen payload'
}
$parent = Get-Item -LiteralPath $parentPath -Force
$stage = Join-Path $parent.FullName ('.cpu-candidate-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null
try {
    $path = Join-Path $stage 'payload-inventory.json'
    $hash = & "$PSScriptRoot/write_velopack_payload_inventory.ps1" -AppPath $root -Variant cpu -Commit $Commit -Version $Version -Output $path
    $digest = $hash.Hash.ToLowerInvariant()
    $inventory = Read-VelopackPayloadInventory -Path $path -ExpectedSha256 $digest -Variant cpu
    $stats = Assert-VelopackPayloadFiles -AppPath $root -Inventory $inventory
    $record = [ordered]@{
        schema = 1; variant = 'cpu'; declared_commit = $Commit; declared_version = $Version
        release_eligible = $false; signing_verified = $false; package_asset_binding_verified = $false
        inventory = [ordered]@{ file = 'payload-inventory.json'; sha256 = $digest; files = $stats.files; bytes = $stats.bytes }
        supplied_reports = [ordered]@{
            status = 'checked-fields-only'; payload_binding_verified = $false
            runtime_sha256 = $runtime.sha256; lifecycle_sha256 = $lifecycle.sha256
        }
    }
    $record | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $stage 'cpu-candidate-record.json') -Encoding utf8NoBOM
    [IO.Directory]::Move($stage, $target)
} finally {
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
}
