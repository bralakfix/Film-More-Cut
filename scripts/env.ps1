<#
.SYNOPSIS
  Prepara el entorno de la sesión actual: herramientas de tools\ en el PATH y todas las
  cachés/temporales redirigidas dentro del proyecto. Uso:  . .\scripts\env.ps1
#>
$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root 'tools'

$env:VEDIT_ROOT = $Root
$env:PATH = @(
    (Join-Path $Tools 'node'),
    (Join-Path $Tools 'ffmpeg\bin'),
    (Join-Path $Tools 'git\cmd'),
    $env:PATH
) -join ';'

# Python gestionado por uv dentro del proyecto.
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Tools 'python'
$env:UV_PYTHON_INSTALL_BIN = '0'
$env:UV_PYTHON_PREFERENCE = 'only-managed'
$env:UV_CACHE_DIR = Join-Path $Root 'cache\uv'

# Cachés de terceros dentro del proyecto.
$env:npm_config_cache = Join-Path $Root 'cache\npm'
$env:ELECTRON_CACHE = Join-Path $Root 'cache\electron'
$env:electron_config_cache = $env:ELECTRON_CACHE
$env:HF_HOME = Join-Path $Root 'models\hf'
# Navegadores de Playwright (solo para pruebas de la interfaz; ver scripts\setup_playwright.ps1).
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $Tools 'playwright-browsers'

# Temporales de procesos lanzados desde esta sesión.
$env:TEMP = Join-Path $Root 'temp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
