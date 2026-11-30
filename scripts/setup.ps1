<#
.SYNOPSIS
  Prepara el entorno completo desde cero: herramientas, Python, Node, tipos y compilación.
  Todo se instala dentro del proyecto. Uso:  .\scripts\setup.ps1
#>
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$cFreeBefore = (Get-PSDrive C).Free

& (Join-Path $PSScriptRoot 'fetch-tools.ps1')
. (Join-Path $PSScriptRoot 'env.ps1')

Write-Host "[python] dependencias (uv sync)"
uv sync --python 3.12
if ($LASTEXITCODE -ne 0) { throw 'uv sync falló' }

Write-Host "[node] dependencias (npm install)"
npm install
if ($LASTEXITCODE -ne 0) { throw 'npm install falló' }
# npm no ejecuta scripts de instalación (.npmrc: ignore-scripts=true): el binario de Electron se
# descarga explícitamente (verificando sus checksums; se guarda en cache\electron).
node node_modules\electron\install.js
if ($LASTEXITCODE -ne 0) { throw 'La instalación del binario de Electron falló' }

Write-Host "[ui] tipos desde schemas y compilación"
npm run gen:types
npm run build
if ($LASTEXITCODE -ne 0) { throw 'La compilación falló' }

$deltaMb = [math]::Round(($cFreeBefore - (Get-PSDrive C).Free) / 1MB)
Write-Host "`nEntorno listo. Variación de espacio libre en C: durante la instalación: $deltaMb MB"
Write-Host "(incluye la actividad normal de Windows; las instalaciones del proyecto van a $Root)"
