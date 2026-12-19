#Requires -Version 7.0
# This file is dot-sourced by the release-candidate tools and synthetic tests.

function Get-VelopackPayloadFiles {
    param([Parameter(Mandatory)][string] $AppPath, [Parameter(Mandatory)][ValidateSet('cpu','cu128')][string] $Variant)
    $root = Get-Item -LiteralPath $AppPath -Force -ErrorAction Stop
    $internal = Join-Path $root.FullName '_internal'
    $internalItem = Get-Item -LiteralPath $internal -Force -ErrorAction Stop
    foreach ($directory in @($root, $internalItem)) {
        if (-not $directory.PSIsContainer -or $directory.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'The frozen root and _internal must be ordinary directories'
        }
    }
    $runtimeTypes = @('.exe', '.dll', '.pyd', '.py', '.zip', '.cmd', '.bat', '.ps1', '.manifest')
    $top = @(Get-ChildItem -LiteralPath $root.FullName -Force -ErrorAction Stop |
        Where-Object { -not $_.PSIsContainer -and $_.Extension -in $runtimeTypes })
    $inside = @(Get-ChildItem -LiteralPath $internal -Force -Recurse -ErrorAction Stop)
    $runtimeItems = @($top + $inside)
    if (@($runtimeItems | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count) {
        throw 'Linked or redirected runtime files are not allowed'
    }
    $files = @($runtimeItems | Where-Object { -not $_.PSIsContainer })
    if ($files.Count -eq 0 -or $files.Count -gt 100000) { throw 'Unexpected payload file count' }
    if (-not (Test-Path -LiteralPath (Join-Path $root.FullName 'RumbleJapanese.exe') -PathType Leaf)) {
        throw 'Candidate executable missing'
    }
    $hasCuda = Test-Path -LiteralPath (Join-Path $internal 'torch/lib/torch_cuda.dll') -PathType Leaf
    if ($hasCuda -ne ($Variant -eq 'cu128')) { throw "Payload CUDA DLL presence disagrees with $Variant" }
    foreach ($file in $files) {
        [ordered]@{
            path = [IO.Path]::GetRelativePath($root.FullName, $file.FullName).Replace('\','/')
            size = $file.Length
            sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
        }
    }
}

function Read-VelopackPayloadInventory {
    param([Parameter(Mandatory)][string] $Path,
          [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string] $ExpectedSha256,
          [Parameter(Mandatory)][ValidateSet('cpu','cu128')][string] $Variant)
    $resolved = Resolve-Path -LiteralPath $Path -ErrorAction Stop
    if ($resolved.Provider.Name -ne 'FileSystem') { throw 'Payload inventory must be a filesystem file' }
    $stream = [IO.File]::OpenRead($resolved.ProviderPath)
    try {
        # Bounded read so the digest and parser see exactly the same bytes.
        $limit = 16MB
        $bytes = [byte[]]::new([int]($limit + 1))
        $length = 0
        while (($read = $stream.Read($bytes, $length, $bytes.Length - $length)) -gt 0) {
            $length += $read
            if ($length -gt $limit) { throw 'Payload inventory too large' }
        }
    } finally { $stream.Dispose() }
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $actual = [BitConverter]::ToString($sha.ComputeHash($bytes, 0, $length)).Replace('-', '') }
    finally { $sha.Dispose() }
    if ($actual -ne $ExpectedSha256) { throw 'Payload inventory SHA-256 does not match the candidate record' }
    $inventory = [Text.Encoding]::UTF8.GetString($bytes, 0, $length) | ConvertFrom-Json -AsHashtable -ErrorAction Stop
    if ($inventory.schema -ne 1 -or $inventory.variant -cne $Variant -or
        $inventory.commit -cnotmatch '^[0-9a-f]{40}$' -or
        $inventory.version -cnotmatch '^\d+\.\d+\.\d+$' -or
        @($inventory.files).Count -eq 0 -or @($inventory.files).Count -gt 100000) {
        throw 'Invalid payload inventory or unexpected runtime variant'
    }
    return $inventory
}

function Assert-VelopackPayloadFiles {
    param([Parameter(Mandatory)][string] $AppPath, [Parameter(Mandatory)] $Inventory)
    $expected = [Collections.Generic.Dictionary[string,object]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($file in $Inventory.files) {
        if ($file.path -isnot [string] -or [string]::IsNullOrWhiteSpace($file.path) -or
            ($file.size -isnot [int] -and $file.size -isnot [long]) -or $file.size -lt 0 -or
            $file.sha256 -cnotmatch '^[0-9a-f]{64}$' -or -not $expected.TryAdd($file.path, $file)) {
            throw 'Invalid or duplicate payload inventory entry'
        }
    }
    $files = @(Get-VelopackPayloadFiles -AppPath $AppPath -Variant $Inventory.variant)
    if ($files.Count -ne $expected.Count) { throw 'Installed runtime file count differs from candidate' }
    $total = 0L
    foreach ($actual in $files) {
        $entry = $null
        if (-not $expected.TryGetValue($actual.path, [ref]$entry) -or
            $entry.path -cne $actual.path -or $entry.size -ne $actual.size -or $entry.sha256 -cne $actual.sha256) {
            throw "Installed runtime file differs from candidate: $($actual.path)"
        }
        $total += $actual.size
    }
    return [ordered]@{files = $files.Count; bytes = $total}
}

function Assert-VelopackRuntimeVariant {
    param([Parameter(Mandatory)] $Report, [Parameter(Mandatory)][ValidateSet('cpu','cu128')][string] $Variant)
    if ($null -eq $Report.PSObject.Properties['torch_cuda_version']) { throw 'Missing CUDA build declaration' }
    $expected = if ($Variant -eq 'cu128') { '12.8' } else { $null }
    if ($Report.torch_cuda_version -cne $expected) { throw 'Installed PyTorch runtime does not match the candidate variant' }
}
