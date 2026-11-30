<#
.SYNOPSIS
  Arranca la aplicación.
    .\scripts\dev.ps1            Electron con la UI compilada (como el usuario final)
    .\scripts\dev.ps1 -Hot       Electron + servidor Vite con recarga en caliente
    .\scripts\dev.ps1 -Browser   Solo backend (puerto 8765, sin token) + Vite, para abrir en el navegador
#>
param([switch]$Hot, [switch]$Browser)
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
. (Join-Path $PSScriptRoot 'env.ps1')

if ($Browser) {
    $env:VEDIT_TOKEN = ''
    $backend = Start-Process -PassThru -NoNewWindow (Join-Path $Root '.venv\Scripts\python.exe') '-m vedit_backend --port 8765'
    try { npm run dev:ui } finally { Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue }
    return
}

if ($Hot) {
    $vite = Start-Process -PassThru -NoNewWindow 'npm.cmd' 'run dev:ui'
    $env:VEDIT_UI_DEV_URL = 'http://127.0.0.1:5173/'
    try { npm start } finally { Stop-Process -Id $vite.Id -Force -ErrorAction SilentlyContinue }
    return
}

npm -w app/ui run build
if ($LASTEXITCODE -ne 0) { throw 'La compilación de la UI falló' }
npm start
