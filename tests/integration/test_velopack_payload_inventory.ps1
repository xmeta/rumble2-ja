#Requires -Version 7.0
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/../../packaging/velopack_payload_inventory.ps1"

function Assert-Rejected($Action, $Pattern) {
    try { & $Action } catch {
        if ($_.Exception.Message -match $Pattern) { return }
        throw
    }
    throw "Expected rejection: $Pattern"
}

$temp = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
try {
    $root = Join-Path $temp.FullName 'fixture'
    $internal = Join-Path $root '_internal/torch/lib'
    New-Item -ItemType Directory -Force -Path $internal | Out-Null
    Set-Content -LiteralPath (Join-Path $root 'RumbleJapanese.exe') -Value 'not executable'
    $dll = Join-Path $internal 'cpu.dll'
    Set-Content -LiteralPath $dll -Value 'dependency'
    $file = Join-Path $temp.FullName 'inventory.json'
    $write = "$PSScriptRoot/../../packaging/write_velopack_payload_inventory.ps1"
    $result = & $write -AppPath $root -Variant cpu -Commit ('a' * 40) -Version '0.1.6' -Output $file
    $params = @{ Path = $file; ExpectedSha256 = $result.Hash; Variant = 'cpu' }
    Push-Location -LiteralPath $temp.FullName
    try {
        $params.Path = 'inventory.json'
        $inventory = Read-VelopackPayloadInventory @params
    } finally { Pop-Location }
    $matched = Assert-VelopackPayloadFiles -AppPath $root -Inventory $inventory
    if ($matched.files -ne 2) { throw 'incorrect fixture inventory' }
    Assert-VelopackRuntimeVariant -Report ([pscustomobject]@{ torch_cuda_version=$null }) -Variant cpu
    Assert-VelopackRuntimeVariant -Report ([pscustomobject]@{ torch_cuda_version='12.8' }) -Variant cu128

    Assert-Rejected { Assert-VelopackRuntimeVariant -Report ([pscustomobject]@{ torch_cuda_version='12.8' }) -Variant cpu } 'variant'
    Assert-Rejected { Assert-VelopackRuntimeVariant -Report ([pscustomobject]@{ ok=$true }) -Variant cpu } 'Missing'
    Assert-Rejected { Read-VelopackPayloadInventory -Path $file -ExpectedSha256 ('b' * 64) -Variant cpu } 'SHA-256'
    Assert-Rejected { Read-VelopackPayloadInventory -Path $file -ExpectedSha256 $result.Hash -Variant cu128 } 'variant'
    Set-Content -LiteralPath $dll -Value 'different'
    Assert-Rejected { Assert-VelopackPayloadFiles -AppPath $root -Inventory $inventory } 'differs'
    Set-Content -LiteralPath $dll -Value 'dependency'
    Set-Content -LiteralPath (Join-Path $internal 'extra.dll') -Value 'unexpected'
    Assert-Rejected { Assert-VelopackPayloadFiles -AppPath $root -Inventory $inventory } 'count differs'
    Remove-Item -LiteralPath (Join-Path $internal 'extra.dll')
    Remove-Item -LiteralPath $dll
    Assert-Rejected { Assert-VelopackPayloadFiles -AppPath $root -Inventory $inventory } 'count differs'
    Set-Content -LiteralPath (Join-Path $internal 'torch_cuda.dll') -Value 'CUDA variant fixture only'
    Assert-Rejected { Assert-VelopackPayloadFiles -AppPath $root -Inventory $inventory } 'CUDA DLL presence'
    $cuda = Join-Path $temp.FullName 'gpu-inventory.json'
    $r = & $write -AppPath $root -Variant cu128 -Commit ('b' * 40) -Version '0.1.6' -Output $cuda
    $gpu = Read-VelopackPayloadInventory -Path $cuda -ExpectedSha256 $r.Hash -Variant cu128
    if ((Assert-VelopackPayloadFiles -AppPath $root -Inventory $gpu).files -ne 2) { throw 'CUDA fixture did not match' }
    'Payload inventory smoke: 3 acceptance checks and 8 rejection checks passed'
} finally {
    Remove-Item -LiteralPath $temp.FullName -Recurse -Force
}
