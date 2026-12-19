#Requires -Version 7.0
$ErrorActionPreference = 'Stop'
$packaging = Join-Path $PSScriptRoot '../../packaging'
. "$packaging/velopack_payload_inventory.ps1"

function ExpectFailure([scriptblock] $Action, [string] $Pattern) {
    try { & $Action }
    catch { if ($_.Exception.Message -match $Pattern) { return }; throw }
    throw "Expected failure: $Pattern"
}
$dir = Join-Path ([IO.Path]::GetTempPath()) ('rumble-candidate-test-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path "$dir/app/_internal" -Force | Out-Null
try {
    Set-Content "$dir/app/RumbleJapanese.exe" 'synthetic never executed'
    Set-Content "$dir/app/_internal/runtime.dll" 'synthetic never loaded'
    Set-Content "$dir/lifecycle.json" '{"ok":true,"frozen":true}'
    $base = '{"ok":true,"frozen":true,"kernels_dependency_data":true,"haas_v15_runtime":true,"windows_gui_runtime":true'
    $argsMap = @{AppPath="$dir/app";RuntimeReport="$dir/runtime.json";LifecycleReport="$dir/lifecycle.json";
        Commit=('a'*40);Version='1.2.3';OutputDir="$dir/out"}
    $invoke = { & "$packaging/write_cpu_candidate_record.ps1" @argsMap }
    Set-Content "$dir/runtime.json" ($base + '}')
    ExpectFailure $invoke 'explicitly declare null'
    Set-Content "$dir/runtime.json" ($base + ',"torch_cuda_version":"12.8"}')
    ExpectFailure $invoke 'explicitly declare null'
    Set-Content "$dir/runtime.json" '{'
    ExpectFailure $invoke 'JSON|Unexpected'
    if (Test-Path "$dir/out") { throw 'Invalid reports created output' }
    Set-Content "$dir/runtime.json" ($base + ',"torch_cuda_version":null}')
    & $invoke
    $r = Get-Content "$dir/out/cpu-candidate-record.json" -Raw | ConvertFrom-Json
    if ($r.release_eligible -or $r.signing_verified -or $r.package_asset_binding_verified -or
        $r.supplied_reports.payload_binding_verified -or $r.declared_commit -ne ('a'*40) -or
        $r.declared_version -ne '1.2.3' -or $r.supplied_reports.runtime_sha256 -ne
        (Get-FileHash "$dir/runtime.json" -Algorithm SHA256).Hash) { throw 'Incorrect candidate status or evidence' }
    ExpectFailure $invoke 'already|must not exist'
    $inv = Read-VelopackPayloadInventory "$dir/out/payload-inventory.json" $r.inventory.sha256 cpu
    Add-Content "$dir/app/_internal/runtime.dll" 'changed'
    ExpectFailure { Assert-VelopackPayloadFiles "$dir/app" $inv } 'differs from candidate'
    Add-Content "$dir/out/payload-inventory.json" ' '
    ExpectFailure { Read-VelopackPayloadInventory "$dir/out/payload-inventory.json" $r.inventory.sha256 cpu } 'SHA-256'
    $argsMap.OutputDir = "$dir/app/inside"
    ExpectFailure $invoke 'outside the frozen payload'
    $argsMap.OutputDir = "$dir/app/_internal/../inside"
    ExpectFailure $invoke 'parent traversal'
    $argsMap.OutputDir = "$dir/failed-inventory"
    New-Item -ItemType Directory -Path "$dir/app/_internal/torch/lib" -Force | Out-Null
    Set-Content "$dir/app/_internal/torch/lib/torch_cuda.dll" 'synthetic never loaded'
    ExpectFailure $invoke 'CUDA DLL presence'
    Remove-Item "$dir/app/_internal/torch/lib/torch_cuda.dll"
    if (Test-Path "$dir/failed-inventory") { throw 'Failed inventory produced output' }
    New-Item -ItemType Directory -Path "$dir/real/sub" | Out-Null
    try {
        New-Item -ItemType SymbolicLink -Path "$dir/alias" -Target "$dir/real" | Out-Null
    } catch [System.UnauthorizedAccessException] {
        Write-Warning 'Symlink cases not run: existing OS permissions do not allow creating links'
    }
    if (Test-Path "$dir/alias") {
        $argsMap.OutputDir = "$dir/alias/sub/result"
        ExpectFailure $invoke 'linked ancestors'
        New-Item -ItemType SymbolicLink -Path "$dir/app-alias" -Target $dir | Out-Null
        $argsMap.AppPath = "$dir/app-alias/app"
        $argsMap.OutputDir = "$dir/alias-test-out"
        ExpectFailure $invoke 'linked ancestors'
        $argsMap.AppPath = "$dir/app"
        Write-Output 'CPU candidate record symlink checks passed'
    }
    if ((Test-Path "$dir/app/inside") -or (Test-Path "$dir/real/sub/result") -or
        (Test-Path "$dir/alias-test-out") -or
        (Get-ChildItem -LiteralPath $dir -Force -Recurse -Filter '.cpu-candidate-*')) {
        throw 'Rejected output or staging directory survived'
    }
    Set-Content "$dir/lifecycle.json" '{"ok":"true","frozen":true}'
    $argsMap.OutputDir="$dir/out2"
    ExpectFailure $invoke 'requires true'
    Write-Output 'CPU candidate record synthetic checks passed'
} finally {
    Remove-Item -LiteralPath $dir -Recurse -Force
}
