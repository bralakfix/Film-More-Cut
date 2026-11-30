<#
.SYNOPSIS
  Alterna el FFmpeg del editor (tools\ffmpeg) entre la compilación propia «editoria» (n8.1.3-34) y la «anterior» de BtbN
  (n8.1.3-18), o comprueba cuál está activo. Las huellas salen de scripts\ffmpeg-editoria.json.

.DESCRIPTION
  El editor solo busca FFmpeg en <raíz>\tools\ffmpeg\bin (vedit_engine.media.ffmpeg.find_ffmpeg). La versión activa es la
  carpeta que se llama tools\ffmpeg; la otra espera como tools\ffmpeg-editoria o tools\ffmpeg-anterior.

  Garantías (probadas en la ETAPA 5, 42/42):
  - SHA-256 de ffmpeg.exe y ffprobe.exe de las dos carpetas antes del cambio y de la activa después;
  - sin borrar ni sobrescribir: el cambio son dos renombrados de carpeta y Rename-Item falla si el destino existe;
  - se niega si algún proceso usa un ejecutable de tools\ffmpeg*, si un ejecutable no se puede abrir en exclusiva, si hay
    carpetas tools\ffmpeg* inesperadas o si las huellas no son las conocidas;
  - diario tools\.cambio-ffmpeg.json (se escribe antes de mover nada y se marca «completado»; no se borra): un cambio a
    medias se detecta y solo se toca con -Recuperar, que vuelve al estado de antes;
  - confirma la versión con `ffmpeg -version` / `ffprobe -version`.
  Historial en tools\cambios-ffmpeg.log.

.EXAMPLE
  .\scripts\cambiar-ffmpeg.ps1 -Comprobar                # solo informa (no cambia nada)
  .\scripts\cambiar-ffmpeg.ps1 -Usar anterior -Simular   # muestra lo que haría
  .\scripts\cambiar-ffmpeg.ps1 -Usar anterior            # vuelve al FFmpeg de BtbN
  .\scripts\cambiar-ffmpeg.ps1 -Usar editoria            # vuelve a la compilación propia
  .\scripts\cambiar-ffmpeg.ps1 -Recuperar                # deshace un cambio que quedó a medias
#>
[CmdletBinding(DefaultParameterSetName = 'Comprobar')]
param(
    [Parameter(ParameterSetName = 'Usar', Mandatory)][ValidateSet('editoria', 'anterior')][string]$Usar,
    [Parameter(ParameterSetName = 'Usar')][switch]$Simular,
    # Solo para probar la recuperación: corta el cambio justo después de ese paso (0 = diario escrito, nada movido;
    # 1 = la activa ya está aparte; 2 = la nueva ya es tools\ffmpeg, sin verificar) y deja el diario «en curso».
    [Parameter(ParameterSetName = 'Usar')][ValidateSet(-1, 0, 1, 2)][int]$InterrumpirTrasPaso = -1,
    [Parameter(ParameterSetName = 'Comprobar')][switch]$Comprobar,
    [Parameter(ParameterSetName = 'Recuperar', Mandatory)][switch]$Recuperar
)
$ErrorActionPreference = 'Stop'
$Raiz = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Raiz 'tools'
$Diario = Join-Path $Tools '.cambio-ffmpeg.json'
$Historial = Join-Path $Tools 'cambios-ffmpeg.log'
$Manifiesto = Get-Content (Join-Path $PSScriptRoot 'ffmpeg-editoria.json') -Raw -Encoding utf8 | ConvertFrom-Json
$Conocidas = @{}
foreach ($K in 'editoria', 'anterior') {
    $Conocidas[$K] = @{ ffmpeg = $Manifiesto.$K.ffmpeg_sha256; ffprobe = $Manifiesto.$K.ffprobe_sha256; version = $Manifiesto.$K.version }
}
$Esperadas = @('ffmpeg', 'ffmpeg-editoria', 'ffmpeg-anterior')

function Anotar([string]$Texto) {
    $Linea = "{0}  {1}" -f (Get-Date -Format s), $Texto
    Write-Host $Linea
    $Linea | Out-File -Append -Encoding utf8 $Historial
}
function Fallar([string]$Texto) { Anotar "DETENIDO: $Texto"; exit 1 }

function Huella([string]$Carpeta) {
    $Bin = Join-Path $Carpeta 'bin'
    $F = Join-Path $Bin 'ffmpeg.exe'; $P = Join-Path $Bin 'ffprobe.exe'
    if (-not (Test-Path $F) -or -not (Test-Path $P)) { return [pscustomobject]@{ Version = 'incompleta'; Ffmpeg = $null; Ffprobe = $null } }
    $Hf = (Get-FileHash $F -Algorithm SHA256).Hash.ToLower(); $Hp = (Get-FileHash $P -Algorithm SHA256).Hash.ToLower()
    $V = 'desconocida'
    foreach ($K in $Conocidas.Keys) { if ($Conocidas[$K].ffmpeg -eq $Hf -and $Conocidas[$K].ffprobe -eq $Hp) { $V = $K } }
    [pscustomobject]@{ Version = $V; Ffmpeg = $Hf; Ffprobe = $Hp }
}

function Version([string]$Carpeta, [string]$Esperada) {
    foreach ($Exe in 'ffmpeg.exe', 'ffprobe.exe') {
        $Linea = (& (Join-Path $Carpeta "bin\$Exe") -hide_banner -version 2>&1 | Select-Object -First 1) -join ''
        Anotar "  $Exe -version: $Linea"
        if ($Linea -notmatch [regex]::Escape($Esperada)) { return $false }
    }
    return $true
}

function EnUso {
    $Ocupados = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path -like "$Tools\ffmpeg*" } |
        ForEach-Object { "$($_.ProcessName) (PID $($_.Id)): $($_.Path)" })
    foreach ($D in Get-ChildItem $Tools -Directory -Filter 'ffmpeg*') {
        foreach ($Exe in Get-ChildItem (Join-Path $D.FullName 'bin') -Filter '*.exe' -ErrorAction SilentlyContinue) {
            try { $S = [IO.File]::Open($Exe.FullName, 'Open', 'Read', 'None'); $S.Close() }
            catch { $Ocupados += "abierto por otro proceso: $($Exe.FullName)" }
        }
    }
    return $Ocupados
}

function Estado {
    $Carpetas = @(Get-ChildItem $Tools -Directory -Filter 'ffmpeg*' | Select-Object -ExpandProperty Name)
    $Raras = @($Carpetas | Where-Object { $_ -notin $Esperadas })
    $Info = [ordered]@{}
    foreach ($C in $Carpetas | Where-Object { $_ -in $Esperadas }) { $Info[$C] = Huella (Join-Path $Tools $C) }
    [pscustomobject]@{ Carpetas = $Carpetas; Raras = $Raras; Info = $Info }
}

function Informe($E) {
    Anotar "Carpetas tools\ffmpeg*: $($E.Carpetas -join ', ')"
    foreach ($K in $E.Info.Keys) { Anotar ("  {0,-16} -> {1,-11} ffmpeg {2}  ffprobe {3}" -f $K, $E.Info[$K].Version, $E.Info[$K].Ffmpeg, $E.Info[$K].Ffprobe) }
    if ($E.Raras.Count) { Anotar "  INESPERADAS: $($E.Raras -join ', ')" }
}

function Coherente($E) {
    # Válido: tools\ffmpeg con una versión conocida y, si existe, la otra en tools\ffmpeg-<la otra> con su huella.
    if ($E.Raras.Count) { return "carpetas inesperadas: $($E.Raras -join ', ')" }
    if (-not $E.Info.Contains('ffmpeg')) { return 'no existe tools\ffmpeg (¿cambio a medias? usa -Recuperar)' }
    $Activa = $E.Info['ffmpeg'].Version
    if ($Activa -notin 'editoria', 'anterior') { return "tools\ffmpeg tiene una versión $Activa" }
    $Otra = if ($Activa -eq 'editoria') { 'anterior' } else { 'editoria' }
    if ($E.Info.Contains("ffmpeg-$Otra") -and $E.Info["ffmpeg-$Otra"].Version -ne $Otra) { return "tools\ffmpeg-$Otra contiene la versión $($E.Info["ffmpeg-$Otra"].Version)" }
    if ($E.Info.Contains("ffmpeg-$Activa")) { return "sobra tools\ffmpeg-$Activa (la misma versión que la activa)" }
    return $null
}

$Pendiente = $null
if (Test-Path $Diario) {
    $Pendiente = Get-Content $Diario -Raw -Encoding utf8 | ConvertFrom-Json
    if ($Pendiente.estado -eq 'completado') { $Pendiente = $null }
}

$E = Estado
Anotar "== cambiar-ffmpeg.ps1 ($($PSCmdlet.ParameterSetName)) en $Raiz"
Informe $E

if ($PSCmdlet.ParameterSetName -eq 'Recuperar') {
    if (-not $Pendiente) { Fallar 'no hay ningún cambio a medias que recuperar.' }
    Anotar "Cambio a medias: de '$($Pendiente.desde)' a '$($Pendiente.hacia)' (paso $($Pendiente.paso)). Se vuelve a '$($Pendiente.desde)'."
    $Ocup = EnUso; if ($Ocup.Count) { Fallar "ejecutables en uso: $($Ocup -join '; ')" }
    $Activa = Join-Path $Tools 'ffmpeg'; $Aparte = Join-Path $Tools "ffmpeg-$($Pendiente.desde)"; $Llegada = Join-Path $Tools "ffmpeg-$($Pendiente.hacia)"
    if ((Test-Path $Activa) -and (Huella $Activa).Version -eq $Pendiente.hacia -and -not (Test-Path $Llegada)) { Rename-Item $Activa (Split-Path $Llegada -Leaf); Anotar "  tools\ffmpeg -> ffmpeg-$($Pendiente.hacia)" }
    if (-not (Test-Path $Activa) -and (Test-Path $Aparte) -and (Huella $Aparte).Version -eq $Pendiente.desde) { Rename-Item $Aparte 'ffmpeg'; Anotar "  ffmpeg-$($Pendiente.desde) -> tools\ffmpeg" }
    $E = Estado; Informe $E
    $Error1 = Coherente $E
    if ($Error1) { Fallar "tras recuperar, el estado sigue sin ser coherente: $Error1. Revisión manual necesaria (no se ha borrado nada)." }
    if (-not (Version (Join-Path $Tools 'ffmpeg') $Conocidas[$Pendiente.desde].version)) { Fallar 'la versión activa no es la esperada tras recuperar.' }
    $Pendiente.estado = 'completado'; $Pendiente | Add-Member -Force -NotePropertyName recuperado -NotePropertyValue (Get-Date -Format s)
    $Pendiente | ConvertTo-Json | Out-File -Encoding utf8 $Diario
    Anotar "Recuperado: activo '$($Pendiente.desde)'."
    exit 0
}

if ($Pendiente) { Fallar "hay un cambio a medias ($($Pendiente.desde) -> $($Pendiente.hacia), paso $($Pendiente.paso)). Ejecuta -Recuperar." }
$Problema = Coherente $E
if ($Problema) { Fallar $Problema }
$Activa = $E.Info['ffmpeg'].Version
Anotar "Activo: $Activa ($($Conocidas[$Activa].version))"
if (-not (Version (Join-Path $Tools 'ffmpeg') $Conocidas[$Activa].version)) { Fallar 'la versión que informa el ejecutable activo no es la esperada.' }
$Ocup = EnUso
if ($Ocup.Count) { Anotar "En uso: $($Ocup -join '; ')" } else { Anotar 'Ningún proceso usa los ejecutables.' }

if ($PSCmdlet.ParameterSetName -eq 'Comprobar') { exit 0 }

if ($Usar -eq $Activa) { Anotar "Ya está activo '$Usar': no se cambia nada."; exit 0 }
if (-not $E.Info.Contains("ffmpeg-$Usar")) { Fallar "no existe tools\ffmpeg-${Usar}: no hay a qué cambiar (fetch-tools.ps1 instala la compilación propia)." }
if ($Ocup.Count) { Fallar "ejecutables en uso: $($Ocup -join '; ')" }
$Pasos = @("1. tools\ffmpeg ($Activa) -> tools\ffmpeg-$Activa", "2. tools\ffmpeg-$Usar -> tools\ffmpeg", "3. verificar SHA-256 y -version de '$Usar'")
if ($Simular) { Anotar "SIMULACIÓN (no se cambia nada):"; $Pasos | ForEach-Object { Anotar "  $_" }; exit 0 }

$Reg = [ordered]@{ desde = $Activa; hacia = $Usar; inicio = (Get-Date -Format s); paso = 0; estado = 'en curso' }
$Reg | ConvertTo-Json | Out-File -Encoding utf8 $Diario
if ($InterrumpirTrasPaso -eq 0) { Anotar 'PRUEBA: interrupción tras el paso 0 (diario escrito, nada movido).'; exit 99 }
Rename-Item (Join-Path $Tools 'ffmpeg') "ffmpeg-$Activa"
$Reg.paso = 1; $Reg | ConvertTo-Json | Out-File -Encoding utf8 $Diario; Anotar "  $($Pasos[0])"
if ($InterrumpirTrasPaso -eq 1) { Anotar 'PRUEBA: interrupción tras el paso 1.'; exit 99 }
Rename-Item (Join-Path $Tools "ffmpeg-$Usar") 'ffmpeg'
$Reg.paso = 2; $Reg | ConvertTo-Json | Out-File -Encoding utf8 $Diario; Anotar "  $($Pasos[1])"
if ($InterrumpirTrasPaso -eq 2) { Anotar 'PRUEBA: interrupción tras el paso 2 (sin verificar).'; exit 99 }
$E = Estado; Informe $E
$Problema = Coherente $E
if ($Problema -or $E.Info['ffmpeg'].Version -ne $Usar) { Fallar "verificación posterior fallida: $Problema. Ejecuta -Recuperar." }
if (-not (Version (Join-Path $Tools 'ffmpeg') $Conocidas[$Usar].version)) { Fallar 'la versión activa no es la esperada. Ejecuta -Recuperar.' }
$Reg.paso = 3; $Reg.estado = 'completado'; $Reg.fin = (Get-Date -Format s)
$Reg | ConvertTo-Json | Out-File -Encoding utf8 $Diario
Anotar "Cambio completado: activo '$Usar' ($($Conocidas[$Usar].version))."
exit 0
