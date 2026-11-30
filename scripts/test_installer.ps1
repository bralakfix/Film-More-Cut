<#
.SYNOPSIS
  Prueba el instalador «en limpio»: instala en una carpeta nueva fuera del proyecto, con un entorno sin nada del repositorio
  (sin VEDIT_ROOT, sin tools\, sin .venv), ejecuta la autoprueba de la app instalada, abre la ventana, desinstala y comprueba
  que los datos del usuario se conservan. Informa también de cuánto cambió el espacio libre de C:.
  Uso:  .\scripts\test_installer.ps1 [-Installer ruta.exe] [-Target D:\prueba-limpia]
#>
param(
    [string]$Installer = '',
    [string]$Target = 'D:\vedit-prueba-limpia'
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Installer) {
    # El más reciente: por orden alfabético «0.10.0» va antes que «0.12.0» y se probaba un instalador antiguo.
    $Installer = (Get-ChildItem (Join-Path $Root 'build\installer') -Filter '*-instalador.exe' | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
}
Write-Host "Instalador a probar: $Installer"
if (-not (Test-Path $Installer)) { throw "No se encuentra el instalador: $Installer (ejecuta .\scripts\package.ps1)" }
if ($Target.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase)) { throw 'La prueba en limpio debe hacerse fuera de la carpeta del proyecto.' }

$app = Join-Path $Target 'Film-More-Cut'
$results = [ordered]@{}
function Check($name, [bool]$ok, $detail = '') { $script:results[$name] = $ok; Write-Host ("{0,-62} {1} {2}" -f $name, $(if ($ok) { 'OK' } else { 'FALLÓ' }), $detail) }

# Entorno limpio: solo lo mínimo de Windows (nada de node, uv, git ni del repositorio).
function Clean-Env($psi) {
    $keep = 'SystemRoot', 'windir', 'ComSpec', 'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'USERNAME', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE', 'OS', 'PATHEXT'
    $psi.EnvironmentVariables.Clear()
    foreach ($k in $keep) { if (Test-Path "env:$k") { $psi.EnvironmentVariables[$k] = (Get-Item "env:$k").Value } }
    $psi.EnvironmentVariables['PATH'] = "$env:SystemRoot\System32;$env:SystemRoot"
    $psi.EnvironmentVariables['TEMP'] = "$app\vedit\temp"
    $psi.EnvironmentVariables['TMP'] = "$app\vedit\temp"
}

if (Test-Path $Target) { Remove-Item -Recurse -Force $Target }
New-Item -ItemType Directory -Force $Target | Out-Null
$cBefore = (Get-PSDrive C).Free
$dBefore = (Get-PSDrive D).Free

# 1) Instalar en silencio.
$t0 = Get-Date
$p = Start-Process -FilePath $Installer -ArgumentList "/S /D=$app" -Wait -PassThru   # /D va el último y sin comillas (aunque la ruta tenga espacios)
$installSeconds = [math]::Round(((Get-Date) - $t0).TotalSeconds)
Check 'El instalador termina sin error' ($p.ExitCode -eq 0) "(código $($p.ExitCode), $installSeconds s)"
Check 'Está el ejecutable y la carpeta vedit' ((Test-Path "$app\Film-More-Cut.exe") -and (Test-Path "$app\vedit\runtime\python\python.exe") -and (Test-Path "$app\vedit\tools\ffmpeg\bin\ffmpeg.exe"))
# electron-builder copia el instalador (1,3 GB) a %LOCALAPPDATA%\@veditdesktop-updater; build\installer.nsh lo impide.
$updaterCache = Join-Path $env:LOCALAPPDATA '@veditdesktop-updater'
Check 'No deja una copia del instalador en C: (caché de actualizaciones)' (-not (Test-Path $updaterCache)) $(if (Test-Path $updaterCache) { "($updaterCache)" })
$sizeMb = [math]::Round(((Get-ChildItem $app -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB)
Write-Host "  instalado: $sizeMb MB en $app"

# 2) Autoprueba con el entorno limpio.
$report = Join-Path $Target 'informe.json'
$psi = New-Object System.Diagnostics.ProcessStartInfo "$app\Film-More-Cut.exe"
$psi.Arguments = "--vedit-selftest `"$report`""
$psi.UseShellExecute = $false
$psi.WorkingDirectory = $Target
Clean-Env $psi
$t0 = Get-Date
$proc = [System.Diagnostics.Process]::Start($psi)
$finished = $proc.WaitForExit(300000)
$selfSeconds = [math]::Round(((Get-Date) - $t0).TotalSeconds)
Check 'La autoprueba de la app instalada termina' $finished "($selfSeconds s)"
if (Test-Path $report) {
    $r = Get-Content $report -Raw -Encoding utf8 | ConvertFrom-Json
    foreach ($s in $r.steps) { Check ("  " + $s.name) ([bool]$s.ok) $(if (-not $s.ok) { $s.detail } else { "($([math]::Round($s.seconds,1)) s)" }) }
    Check 'Autoprueba completa' ([bool]$r.ok)
} else { Check 'Autoprueba completa' $false '(no se escribió informe)' }
Check 'La autoprueba escribió sus datos dentro de la instalación' (Test-Path "$app\vedit\projects")

# 3) Abrir la ventana de verdad y cerrarla.
$psi2 = New-Object System.Diagnostics.ProcessStartInfo "$app\Film-More-Cut.exe"
$psi2.UseShellExecute = $false
$psi2.WorkingDirectory = $Target
Clean-Env $psi2
$psi2.EnvironmentVariables['VEDIT_CLOSE_PROMPT'] = 'off'  # cierra sin nadie delante: sin el aviso «¿Estás seguro…?»
$gui = [System.Diagnostics.Process]::Start($psi2)
$title = ''
for ($i = 0; $i -lt 60 -and -not $title; $i++) { Start-Sleep -Seconds 1; $gui.Refresh(); $title = $gui.MainWindowTitle }
Check 'La ventana de la app se abre' ($title -like '*Film-More-Cut*') "(«$title»)"
$null = $gui.CloseMainWindow()
$closed = $gui.WaitForExit(20000)
Check 'Cerrar la ventana cierra la app' $closed
Start-Sleep -Seconds 2
$leftover = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($app, [StringComparison]::OrdinalIgnoreCase) }
Check 'No quedan procesos de la app (servicio incluido)' (-not $leftover) $(if ($leftover) { ($leftover | ForEach-Object Name) -join ',' })

# 4) Los datos del usuario se conservan al desinstalar.
$keepFile = Join-Path $app 'vedit\projects\conservar.txt'
Set-Content -Path $keepFile -Value 'datos del usuario' -Encoding utf8
$un = Get-ChildItem $app -Filter 'Uninstall*.exe' | Select-Object -First 1
if ($un) {
    $u = Start-Process -FilePath $un.FullName -ArgumentList '/S' -Wait -PassThru
    Start-Sleep -Seconds 3
    Check 'El desinstalador termina sin error' ($u.ExitCode -eq 0) "(código $($u.ExitCode))"
} else { Check 'El desinstalador termina sin error' $false '(no se encontró)' }
Check 'Se quitó el programa' (-not (Test-Path "$app\Film-More-Cut.exe") -and -not (Test-Path "$app\vedit\runtime"))
Check 'Se conservaron los datos del usuario' (Test-Path $keepFile)

$cDeltaMb = [math]::Round(($cBefore - (Get-PSDrive C).Free) / 1MB)
$dDeltaMb = [math]::Round(($dBefore - (Get-PSDrive D).Free) / 1MB)
Write-Host "`nVariación de espacio libre: C: $cDeltaMb MB (actividad normal de Windows incluida) · D: $dDeltaMb MB"
$failed = @($results.GetEnumerator() | Where-Object { -not $_.Value }).Count
Write-Host $(if ($failed -eq 0) { 'Instalación en limpio: TODO OK' } else { "Instalación en limpio: $failed comprobación(es) fallaron" })
exit $failed
