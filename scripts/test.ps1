<#
.SYNOPSIS
  Ejecuta todas las verificaciones: pytest, capas (import-linter), lint (ruff), vitest y tipos.
  Uso:  .\scripts\test.ps1 [-Quick]   (-Quick omite las pruebas de integración con FFmpeg/GPU)
#>
param([switch]$Quick)
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
. (Join-Path $PSScriptRoot 'env.ps1')

$results = [ordered]@{}
function Step($name, [scriptblock]$cmd) {
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    & $cmd
    $results[$name] = ($LASTEXITCODE -eq 0)
}

$py = Join-Path $Root '.venv\Scripts\python.exe'
Step 'pytest' { if ($Quick) { & $py -m pytest -q -m 'not integration' } else { & $py -m pytest -q } }
Step 'capas (import-linter)' { & (Join-Path $Root '.venv\Scripts\lint-imports.exe') }
Step 'lint (ruff)' { & (Join-Path $Root '.venv\Scripts\ruff.exe') check engine ai backend tests }
Step 'vitest + tipos' { npm test }

Write-Host "`n=== Resumen ===" -ForegroundColor Cyan
$failed = 0
foreach ($k in $results.Keys) {
    $ok = $results[$k]
    if (-not $ok) { $failed++ }
    Write-Host ("{0,-24} {1}" -f $k, ($(if ($ok) { 'OK' } else { 'FALLÓ' })))
}
exit $failed
