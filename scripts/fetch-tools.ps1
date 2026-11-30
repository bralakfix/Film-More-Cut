<#
.SYNOPSIS
  Descarga e instala las herramientas portátiles del proyecto en tools\ (nada en C:).
.DESCRIPTION
  Versiones fijadas abajo. Cada descarga se verifica con el SHA-256 publicado por su
  fuente oficial antes de extraerse. Es idempotente: si una herramienta ya está
  instalada en la versión fijada, se omite.

  FFmpeg es una excepción: el editor usa una COMPILACIÓN PROPIA (win64-editoria, n8.1.3-34-ga35157abb9), descrita en
  scripts\ffmpeg-editoria.json. Este script nunca la descarga ni la sustituye:
  - si tools\ffmpeg ya existe, solo comprueba e informa de cuál es (propia, anterior de BtbN o desconocida), también con
    -Force, que no afecta a FFmpeg;
  - si no existe, la instala desde el .zip local de la compilación (build\ffmpeg-editoria\artefactos), verificando el
    SHA-256 del .zip y de ffmpeg.exe, ffprobe.exe y LICENSE.txt; si el .zip no está, se detiene y lo explica;
  - para volver al FFmpeg anterior de BtbN (o a la compilación propia) se usa scripts\cambiar-ffmpeg.ps1;
  - para obtener un FFmpeg externo de BtbN hay que pedirlo expresamente con -DescargarFfmpegBtbN: se descarga en
    tools\externo\ffmpeg-btbn (nunca en tools\ffmpeg) y no se activa; activarlo es una decisión manual aparte.
#>
[CmdletBinding()]
param(
    [switch]$Force,
    # Descarga explícita del FFmpeg «latest» de BtbN (rama 8.1, GPL) en tools\externo\ffmpeg-btbn, sin activarlo.
    [switch]$DescargarFfmpegBtbN,
    # Solo la parte de FFmpeg (comprobar o instalar la compilación propia), sin tocar Python, Node ni Git.
    [switch]$SoloFfmpeg
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root 'tools'
$Dl = Join-Path $Tools '_downloads'
New-Item -ItemType Directory -Force -Path $Tools, $Dl | Out-Null

# --- Versiones fijadas ---------------------------------------------------------
$PythonVersion = '3.12'
$NodeVersion   = 'v24.22.0'                                   # LTS "Krypton"
# FFmpeg: compilación propia, fijada en scripts\ffmpeg-editoria.json (versión, commit, .zip y huellas).
$FfmpegManifest = Join-Path $PSScriptRoot 'ffmpeg-editoria.json'
$FfmpegBtbNAsset = 'ffmpeg-n8.1-latest-win64-gpl-8.1.zip'      # solo con -DescargarFfmpegBtbN (versión NO fijada: «latest»)
$GitTag        = 'v2.56.0.windows.2'
$GitAsset      = 'PortableGit-2.56.0.2-64-bit.7z.exe'

$GhHeaders = @{ 'User-Agent' = 'claude-edicion-setup' }

function Get-File($Url, $Dest) {
    if ((Test-Path $Dest) -and -not $Force) { Write-Host "  ya descargado: $(Split-Path -Leaf $Dest)"; return }
    Write-Host "  descargando $Url"
    Invoke-WebRequest -Uri $Url -OutFile $Dest -Headers $GhHeaders -UseBasicParsing
}

function Assert-Sha256($Path, $Expected) {
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
    if ($actual -ne $Expected.ToLowerInvariant()) {
        Remove-Item -LiteralPath $Path -Force
        throw "SHA-256 no coincide para $(Split-Path -Leaf $Path): esperado $Expected, obtenido $actual"
    }
    Write-Host "  SHA-256 verificado"
}

function Assert-Sha256Keep($Path, $Expected) {
    # Como Assert-Sha256, pero sin borrar el archivo si no coincide (el .zip de la compilación propia no se puede volver
    # a descargar).
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
    if ($actual -ne $Expected.ToLowerInvariant()) {
        throw "SHA-256 no coincide para $(Split-Path -Leaf $Path): esperado $Expected, obtenido $actual (no se ha borrado)"
    }
    Write-Host "  SHA-256 verificado"
}

function Expand-Single($Zip, $Target) {
    # Extrae un zip cuyo contenido está dentro de una carpeta raíz única y la aplana en $Target.
    $tmp = Join-Path $Dl ('x_' + [IO.Path]::GetFileNameWithoutExtension($Zip))
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    Expand-Archive -LiteralPath $Zip -DestinationPath $tmp
    $inner = Get-ChildItem -LiteralPath $tmp
    $src = if ($inner.Count -eq 1 -and $inner[0].PSIsContainer) { $inner[0].FullName } else { $tmp }
    if (Test-Path $Target) { Remove-Item -Recurse -Force $Target }
    Move-Item -LiteralPath $src -Destination $Target
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
}

if (-not $SoloFfmpeg) {
# --- Python (vía uv, instalado dentro de tools\python) ------------------------
Write-Host "[python] $PythonVersion"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Tools 'python'
$env:UV_CACHE_DIR = Join-Path $Root 'cache\uv'
$env:UV_PYTHON_INSTALL_BIN = '0'   # no crear accesos python3.x.exe en C:\Users\...\.local\bin
uv python install $PythonVersion
if ($LASTEXITCODE -ne 0) { throw 'uv python install falló' }

# --- Node.js portátil ---------------------------------------------------------
$NodeDir = Join-Path $Tools 'node'
$nodeExe = Join-Path $NodeDir 'node.exe'
if ((Test-Path $nodeExe) -and ((& $nodeExe --version) -eq $NodeVersion) -and -not $Force) {
    Write-Host "[node] $NodeVersion ya instalado"
} else {
    Write-Host "[node] $NodeVersion"
    $name = "node-$NodeVersion-win-x64.zip"
    $zip = Join-Path $Dl $name
    Get-File "https://nodejs.org/dist/$NodeVersion/$name" $zip
    $sums = (Invoke-WebRequest "https://nodejs.org/dist/$NodeVersion/SHASUMS256.txt" -UseBasicParsing).Content
    $expected = ($sums -split "`n" | Where-Object { $_ -match "\s$([regex]::Escape($name))$" }) -replace '\s.*$', ''
    Assert-Sha256 $zip $expected
    Expand-Single $zip $NodeDir
}
}

# --- FFmpeg (compilación propia win64-editoria, GPL v3) ----------------------------
# Nunca se descarga ni se sustituye automáticamente: ver la cabecera y scripts\ffmpeg-editoria.json.
$FfDir = Join-Path $Tools 'ffmpeg'
$FfM = Get-Content $FfmpegManifest -Raw -Encoding utf8 | ConvertFrom-Json
$FfPropia = $FfM.editoria
function Get-Sha256Lower($Path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant() }
if (Test-Path (Join-Path $FfDir 'bin\ffmpeg.exe')) {
    $h = Get-Sha256Lower (Join-Path $FfDir 'bin\ffmpeg.exe')
    $quien = if ($h -eq $FfPropia.ffmpeg_sha256) { "compilación propia $($FfPropia.version) (verificada)" }
             elseif ($h -eq $FfM.anterior.ffmpeg_sha256) { "FFmpeg ANTERIOR de BtbN $($FfM.anterior.version); para volver a la propia: scripts\cambiar-ffmpeg.ps1 -Usar editoria" }
             else { "FFmpeg DESCONOCIDO (SHA-256 $h): no es la compilación del editor; revísalo" }
    Write-Host "[ffmpeg] instalado: $quien"
    if ($Force) { Write-Host "[ffmpeg] -Force no sustituye FFmpeg (protección de la compilación propia); para cambiar de versión: scripts\cambiar-ffmpeg.ps1" }
} else {
    Write-Host "[ffmpeg] compilación propia $($FfPropia.version) (commit FFmpeg $($FfPropia.ffmpeg_commit))"
    $zip = Join-Path $Root ($FfPropia.zip -replace '/', '\')
    if (-not (Test-Path -LiteralPath $zip)) {
        throw "No está el .zip de la compilación propia de FFmpeg ($zip). Cópialo desde la copia de seguridad de la compilación (ver docs\LICENCIAS.md) o recompílalo; este script no descarga otro FFmpeg en su lugar."
    }
    Assert-Sha256Keep $zip $FfPropia.zip_sha256
    $staging = Join-Path $Tools 'ffmpeg-instalando'
    if (Test-Path $staging) { throw "Existe $staging de una instalación anterior interrumpida: revísalo (no se borra automáticamente)." }
    $tmp = Join-Path $Dl 'x_ffmpeg-editoria'
    if (Test-Path $tmp) { throw "Existe ${tmp}: revísalo (no se borra automáticamente)." }
    Expand-Archive -LiteralPath $zip -DestinationPath $tmp
    $inner = @(Get-ChildItem -LiteralPath $tmp)
    if ($inner.Count -ne 1 -or -not $inner[0].PSIsContainer) { throw 'El .zip de FFmpeg no tiene la carpeta raíz única esperada.' }
    Move-Item -LiteralPath $inner[0].FullName -Destination $staging
    foreach ($par in @(@('bin\ffmpeg.exe', $FfPropia.ffmpeg_sha256), @('bin\ffprobe.exe', $FfPropia.ffprobe_sha256), @('LICENSE.txt', $FfPropia.license_sha256))) {
        $real = Get-Sha256Lower (Join-Path $staging $par[0])
        if ($real -ne $par[1]) { throw "SHA-256 de $($par[0]) distinto del esperado ($real); se deja en $staging para revisarlo." }
    }
    Rename-Item -LiteralPath $staging -NewName 'ffmpeg'   # falla si tools\ffmpeg ya existe: nunca se sobrescribe
    Write-Host "  instalado en $FfDir (SHA-256 de ffmpeg.exe, ffprobe.exe y LICENSE.txt verificados)"
}
if ($DescargarFfmpegBtbN) {
    # Descarga EXPLÍCITA de un FFmpeg externo de BtbN, solo para comparar o volver a una build pública. No se activa.
    $ExtDir = Join-Path $Tools 'externo\ffmpeg-btbn'
    if (Test-Path $ExtDir) { throw "Ya existe ${ExtDir}: no se sobrescribe." }
    Write-Host "[ffmpeg externo] $FfmpegBtbNAsset (BtbN «latest», versión NO fijada) -> $ExtDir"
    $base = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest'
    $zipExt = Join-Path $Dl $FfmpegBtbNAsset
    Get-File "$base/$FfmpegBtbNAsset" $zipExt
    $sums = (Invoke-WebRequest "$base/checksums.sha256" -Headers $GhHeaders -UseBasicParsing).Content
    if ($sums -is [byte[]]) { $sums = [Text.Encoding]::UTF8.GetString($sums) }
    $expected = ($sums -split "`n" | Where-Object { $_ -match [regex]::Escape($FfmpegBtbNAsset) }) -replace '\s.*$', ''
    Assert-Sha256 $zipExt $expected
    New-Item -ItemType Directory -Force -Path (Split-Path $ExtDir) | Out-Null
    Expand-Single $zipExt $ExtDir
    Write-Host "  descargado en $ExtDir. NO está activo: el editor sigue usando tools\ffmpeg."
}

if (-not $SoloFfmpeg) {
# --- Git portátil ---------------------------------------------------------------
$GitDir = Join-Path $Tools 'git'
if ((Test-Path (Join-Path $GitDir 'cmd\git.exe')) -and -not $Force) {
    Write-Host "[git] ya instalado"
} else {
    Write-Host "[git] $GitAsset"
    $rel = Invoke-RestMethod "https://api.github.com/repos/git-for-windows/git/releases/tags/$GitTag" -Headers $GhHeaders
    $asset = $rel.assets | Where-Object name -eq $GitAsset
    $exe = Join-Path $Dl $GitAsset
    Get-File $asset.browser_download_url $exe
    Assert-Sha256 $exe ($asset.digest -replace '^sha256:', '')
    # Autoextraíble 7-Zip oficial: -o destino, -y sin preguntas.
    & $exe "-o$GitDir" -y | Out-Null
    if (-not (Test-Path (Join-Path $GitDir 'cmd\git.exe'))) { throw 'La extracción de PortableGit falló' }
}
}

Remove-Item -Recurse -Force $Dl
Write-Host "`nHerramientas instaladas en $Tools"
