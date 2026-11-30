<#
.SYNOPSIS
  Instala Playwright para Python y Chromium sin interfaz, solo para probar la interfaz web del editor
  (la Skill webapp-testing). Va en un entorno aparte, tools\playwright-venv, para que no entre en el
  instalador del editor (que copia .venv), y los navegadores en tools\playwright-browsers. Nada en C:.
  Uso:  .\scripts\setup_playwright.ps1
  Después:  tools\playwright-venv\Scripts\python.exe <script de Playwright>   (tras . .\scripts\env.ps1)
#>
# 'Continue': uv y Playwright informan por stderr; los fallos se detectan por el código de salida.
$ErrorActionPreference = 'Continue'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
. (Join-Path $PSScriptRoot 'env.ps1')

$Version = '1.64.1'   # Playwright para Python, Apache-2.0
$Venv = Join-Path $Root 'tools\playwright-venv'
$Py = Join-Path $Venv 'Scripts\python.exe'
$cFreeBefore = (Get-PSDrive C).Free

if (-not (Test-Path $Py)) {
    uv venv $Venv --python 3.12 --clear   # sin python.exe es un resto de un intento fallido
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el entorno de Playwright.' }
}
uv pip install --python $Py "playwright==$Version"
if ($LASTEXITCODE -ne 0) { throw 'No se pudo instalar Playwright.' }
& $Py -m playwright install chromium --only-shell
if ($LASTEXITCODE -ne 0) { throw 'No se pudo instalar Chromium para Playwright.' }

$size = { param($p) '{0:N0} MB' -f ((Get-ChildItem $p -Recurse -File | Measure-Object Length -Sum).Sum / 1MB) }
Write-Host ("Entorno: {0}  ·  Navegadores: {1}" -f (& $size $Venv), (& $size $env:PLAYWRIGHT_BROWSERS_PATH))
Write-Host ('Cambio de espacio libre en C: {0:N1} MB' -f (((Get-PSDrive C).Free - $cFreeBefore) / 1MB))
