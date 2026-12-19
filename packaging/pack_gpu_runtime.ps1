param(
    [Parameter(Mandatory=$true)][string]$PackDir,
    [Parameter(Mandatory=$true)][string]$OutputDir
)
$ErrorActionPreference = 'Stop'
# Preserve the entire compatible frozen runtime, not a mixture of CPU/CUDA DLLs.
$id = 'win-x64-py313-torch2.11.0-cu128'
$PackDir = (Resolve-Path -LiteralPath $PackDir).Path
if (-not (Test-Path -LiteralPath (Join-Path $PackDir 'RumbleJapanese.exe') -PathType Leaf)) { throw 'Missing executable' }
if (-not (Test-Path -LiteralPath (Join-Path $PackDir '_internal/torch/lib/torch_cuda.dll') -PathType Leaf)) { throw 'Missing CUDA runtime' }
if (Test-Path -LiteralPath $OutputDir) { throw 'Output directory must not exist' }
New-Item -ItemType Directory -Path $OutputDir | Out-Null
$OutputDir = (Resolve-Path -LiteralPath $OutputDir).Path
Push-Location $PackDir
try {
    7z a -t7z -mx=5 -v1800m (Join-Path $OutputDir "$id.7z") '.\*'
    if ($LASTEXITCODE -ne 0) { throw 'GPU archive generation failed' }
} finally { Pop-Location }
$files = @(Get-ChildItem -LiteralPath $OutputDir -File | Sort-Object Name)
if ($files.Count -eq 0) { throw 'Missing runtime parts' }
$parts = @()
for ($i = 0; $i -lt $files.Count; $i++) {
    $f = $files[$i]
    if ($f.Name -ne ('{0}.7z.{1:D3}' -f $id, ($i+1)) -or $f.Length -le 0 -or $f.Length -gt 1800MB) { throw 'Invalid runtime part' }
    $parts += @{name=$f.Name; size=$f.Length; sha256=(Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLowerInvariant()}
}
@{runtime_id=$id; commit=(git rev-parse HEAD); parts=$parts} | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $OutputDir 'gpu-runtime.json') -Encoding utf8
7z t (Join-Path $OutputDir "$id.7z.001")
if ($LASTEXITCODE -ne 0) { throw 'GPU archive integrity test failed' }
Get-Content -LiteralPath (Join-Path $OutputDir 'gpu-runtime.json')
