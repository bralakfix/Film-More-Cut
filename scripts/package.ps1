<#
.SYNOPSIS
  Construye el instalador de Windows (NSIS) en build\installer\.
  Uso:  .\scripts\package.ps1 [-SkipBuild]

  1. Compila la interfaz y la app de Electron (omitible con -SkipBuild).
  2. Regenera el inventario de licencias (scripts\gen_licenses.py).
  3. Prepara build\stage\vedit: Python, paquetes, FFmpeg, configuración, esquemas, recursos (scripts\stage_installer.py).
  4. Empaqueta con electron-builder. Su caché (NSIS y demás) va a cache\electron-builder, no a C:.
  Los modelos de IA no se incluyen: se descargan desde la app con confirmación de tamaño y licencia.
#>
param([switch]$SkipBuild, [switch]$SkipStage)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
. (Join-Path $PSScriptRoot 'env.ps1')

$cFreeBefore = (Get-PSDrive C).Free
$py = Join-Path $Root '.venv\Scripts\python.exe'
$env:ELECTRON_BUILDER_CACHE = Join-Path $Root 'cache\electron-builder'
$env:CSC_IDENTITY_AUTO_DISCOVERY = 'false'   # sin firma digital (exige un certificado de pago)
New-Item -ItemType Directory -Force $env:ELECTRON_BUILDER_CACHE | Out-Null

if (-not $SkipBuild) {
    Write-Host '[1/4] compilación (interfaz y app de Electron)'
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'La compilación falló' }
}
Write-Host '[2/4] inventario de licencias'
& $py (Join-Path $PSScriptRoot 'gen_licenses.py')
if ($LASTEXITCODE -ne 0) { throw 'gen_licenses.py falló' }
if (-not $SkipStage) {
    Write-Host '[3/4] carpeta del instalador (build\stage\vedit)'
    & $py (Join-Path $PSScriptRoot 'stage_installer.py')
    if ($LASTEXITCODE -ne 0) { throw 'stage_installer.py falló' }
}
Write-Host '[4/4] electron-builder (NSIS)'
npm -w app/desktop run dist
if ($LASTEXITCODE -ne 0) { throw 'electron-builder falló' }

# El más reciente (por orden alfabético «0.10.0» va antes que «0.12.0»).
$out = Get-ChildItem (Join-Path $Root 'build\installer') -Filter '*-instalador.exe' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$deltaMb = [math]::Round(($cFreeBefore - (Get-PSDrive C).Free) / 1MB)
Write-Host ("`nInstalador: {0} ({1:N0} MB)" -f $out.FullName, ($out.Length / 1MB))
Write-Host "Variación de espacio libre en C: durante el empaquetado: $deltaMb MB (actividad normal de Windows incluida)"
