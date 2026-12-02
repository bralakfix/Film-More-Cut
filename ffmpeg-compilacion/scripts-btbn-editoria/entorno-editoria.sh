#!/bin/bash
# Editor IA — entorno obligatorio antes de download.sh, makeimage.sh y build.sh (ETAPA4 §16).
#
# Uso, desde la raíz de esta copia de trabajo (en Ubuntu/WSL o en Git Bash):
#     source ./entorno-editoria.sh && QUICKBUILD=1 ./makeimage.sh win64 editoria 8.1
#
# Si cualquier comprobación falla o no se puede hacer, no exporta nada y devuelve 1:
#   1. la copia de trabajo debe estar en D:;
#   2. en WSL, el disco de la distribución actual debe estar en D: (se lee del registro de Windows);
#   3. el disco de datos de Docker Desktop debe estar en D: (settings-store.json);
#   4. el intercambio de WSL debe estar en D: o desactivado (.wslconfig);
#   5. mktemp debe crear dentro de <copia>/.tmp.
# Si todo es correcto, exporta TMPDIR/TMP/TEMP y fija las imágenes base por digest.

# Imágenes base fijadas (ETAPA4 §16.1; manifiestos linux/amd64 publicados el 2026-10-31).
EDITORIA_DIGEST_BASE_WIN64='sha256:4e953757f189eca1bd70a29831af35a0d7b6f5c783939179fabafff64ea82f0d'
EDITORIA_DIGEST_BASE='sha256:f157b2efe6aa897175b86902f51f743c32ce6194e228b0f5bb32b3f967c3e148'

_editoria_falla() {
    echo "entorno-editoria: $*. No se continúa." >&2
    return 1
}

# Ruta de Windows ("D:\x" o "\\?\D:\x") -> 0 si está en D:.
_editoria_windows_en_d() {
    local r="${1#\\\\?\\}"
    [[ "$r" =~ ^[Dd]:\\ ]]
}

# Variable de entorno de Windows (APPDATA, LOCALAPPDATA, USERPROFILE). Falla si no se puede leer.
_editoria_var_windows() {
    local v="${!1:-}"                     # Git Bash hereda las de Windows
    if [[ -z "$v" && -n "${WSL_DISTRO_NAME:-}" ]]; then
        v="$(cd /mnt/c 2>/dev/null; cmd.exe /d /c "echo %$1%" 2>/dev/null | tr -d '\r')"
    fi
    [[ -n "$v" && "$v" != *%* ]] || return 1
    printf '%s\n' "$v"
}

# Ruta de Windows -> ruta del shell actual.
_editoria_a_posix() {
    if command -v wslpath >/dev/null 2>&1; then
        wslpath -u "$1"
    elif command -v cygpath >/dev/null 2>&1; then
        cygpath -u "$1"
    else
        return 1
    fi
}

# BasePath de una distribución WSL según el registro. Falla si el registro no se puede leer
# o si no hay exactamente una distribución con ese nombre.
_editoria_basepath_wsl() {
    local salida lineas
    salida="$(cd /mnt/c 2>/dev/null; MSYS_NO_PATHCONV=1 reg.exe query 'HKCU\Software\Microsoft\Windows\CurrentVersion\Lxss' /s 2>/dev/null)" || return 1
    lineas="$(printf '%s\n' "$salida" | tr -d '\r' | awk -v d="$1" '
        /^HKEY/ { k = $0 }
        /REG_(EXPAND_)?SZ/ { v = $0; sub(/^.*REG_(EXPAND_)?SZ[ \t]+/, "", v)
                             if ($1 == "BasePath") b[k] = v; if ($1 == "DistributionName") n[k] = v }
        END { for (k in n) if (n[k] == d && b[k] != "") print b[k] }')"
    [[ -n "$lineas" && "$lineas" != *$'\n'* ]] || return 1
    printf '%s\n' "$lineas"
}

_editoria_cargar() {
    local raiz tmp base appdata localappdata perfil ajustes valor wslconfig prueba

    raiz="$(pwd -P)"

    # 1. Copia de trabajo.
    case "$raiz" in
        /mnt/d/*|/d/*) ;;
        /mnt/*|/[a-zA-Z]/*) _editoria_falla "la copia de trabajo ($raiz) no está en D:"; return 1 ;;
        *)
            [[ -n "${WSL_DISTRO_NAME:-}" ]] || { _editoria_falla "no se reconoce la unidad de $raiz"; return 1; } ;;
    esac

    # 2. Disco de la distribución WSL (también guarda ~/.docker y, si la copia es nativa, todo lo demás).
    if [[ -n "${WSL_DISTRO_NAME:-}" ]]; then
        base="$(_editoria_basepath_wsl "$WSL_DISTRO_NAME")" \
            || { _editoria_falla "no se pudo leer en el registro de Windows dónde está el disco de '$WSL_DISTRO_NAME'"; return 1; }
        _editoria_windows_en_d "$base" \
            || { _editoria_falla "el disco de la distribución '$WSL_DISTRO_NAME' está en $base, no en D:"; return 1; }
        # Ubicación real: el ext4.vhdx tiene que existir en esa carpeta.
        valor="$(_editoria_a_posix "${base#\\\\?\\}\\ext4.vhdx")" && [[ -f "$valor" ]] \
            || { _editoria_falla "no se encuentra el disco real de '$WSL_DISTRO_NAME' en $base"; return 1; }
    fi

    # 3. Datos de Docker Desktop (imágenes, BuildKit de ffbuilder, temporales de los contenedores).
    appdata="$(_editoria_var_windows APPDATA)" || { _editoria_falla "no se pudo leer %APPDATA%"; return 1; }
    localappdata="$(_editoria_var_windows LOCALAPPDATA)" || { _editoria_falla "no se pudo leer %LOCALAPPDATA%"; return 1; }
    ajustes="$(_editoria_a_posix "$appdata\\Docker\\settings-store.json")" \
        || { _editoria_falla "no se pudo convertir la ruta de los ajustes de Docker"; return 1; }
    [[ -r "$ajustes" ]] || { _editoria_falla "no se pudo leer $ajustes"; return 1; }
    valor="$(tr -d '\r\n' < "$ajustes" | grep -o '"CustomWslDistroDir"[[:space:]]*:[[:space:]]*"[^"]*"' | sed -E 's/.*:[[:space:]]*"([^"]*)"/\1/; s/\\\\/\\/g')"
    if [[ -z "$valor" ]]; then
        valor="$localappdata\\Docker\\wsl"   # ubicación por defecto de Docker Desktop
    fi
    _editoria_windows_en_d "$valor" \
        || { _editoria_falla "el disco de datos de Docker Desktop está en $valor, no en D:"; return 1; }
    # Ubicación real: docker_data.vhdx debe existir bajo esa carpeta y no en la de C: por defecto.
    valor="$(_editoria_a_posix "$valor")" && [[ -n "$(find "$valor" -maxdepth 3 -name docker_data.vhdx -print -quit 2>/dev/null)" ]] \
        || { _editoria_falla "no se encuentra docker_data.vhdx en la carpeta de Docker configurada"; return 1; }
    valor="$(_editoria_a_posix "$localappdata\\Docker\\wsl\\disk\\docker_data.vhdx")" \
        || { _editoria_falla "no se pudo convertir la ruta por defecto de Docker"; return 1; }
    [[ ! -e "$valor" ]] || { _editoria_falla "sigue existiendo un docker_data.vhdx en C: ($valor)"; return 1; }

    # 4. Intercambio de WSL (por defecto en %TEMP% de C:).
    perfil="$(_editoria_var_windows USERPROFILE)" || { _editoria_falla "no se pudo leer %USERPROFILE%"; return 1; }
    wslconfig="$(_editoria_a_posix "$perfil\\.wslconfig")" \
        || { _editoria_falla "no se pudo convertir la ruta de .wslconfig"; return 1; }
    [[ -r "$wslconfig" ]] || { _editoria_falla "no existe $wslconfig: el intercambio de WSL iría a C:"; return 1; }
    valor="$(tr -d '\r' < "$wslconfig" | sed -nE 's/^[[:space:]]*swapFile[[:space:]]*=[[:space:]]*//Ip' | tail -n 1 | sed 's/\\\\/\\/g')"
    if ! { _editoria_windows_en_d "$valor" || tr -d '\r' < "$wslconfig" | grep -qiE '^[[:space:]]*swap[[:space:]]*=[[:space:]]*0+[[:space:]]*$'; }; then
        _editoria_falla "$wslconfig no lleva swapFile en D: ni swap=0"; return 1
    fi
    # Dentro de WSL la máquina virtual ya está en marcha: el intercambio configurado debe existir de verdad.
    if [[ -n "${WSL_DISTRO_NAME:-}" ]] && _editoria_windows_en_d "$valor"; then
        valor="$(_editoria_a_posix "$valor")" && [[ -f "$valor" ]] \
            || { _editoria_falla "WSL está en marcha pero no existe su intercambio en D: ($valor)"; return 1; }
    fi

    # 5. Temporales del anfitrión.
    tmp="$raiz/.tmp"
    mkdir -p "$tmp" || { _editoria_falla "no se pudo crear $tmp"; return 1; }
    for prueba in "$(TMPDIR="$tmp" mktemp)" "$(TMPDIR="$tmp" mktemp -d)"; do
        case "$prueba" in
            "$tmp"/?*) rm -rf -- "$prueba" ;;
            *) [[ -n "$prueba" ]] && rm -rf -- "$prueba"
               _editoria_falla "mktemp no crea dentro de $tmp ('$prueba')"; return 1 ;;
        esac
    done

    export TMPDIR="$tmp" TMP="$tmp" TEMP="$tmp"
    # generate.sh: FROM …/base-win64:latest@<digest>; download.sh: …/base:latest@<digest>.
    # Con etiqueta y digest a la vez, Docker y BuildKit usan el digest.
    export DOCKER_TAG_SUFFIX="@$EDITORIA_DIGEST_BASE_WIN64" DL_TAG_SUFFIX="@$EDITORIA_DIGEST_BASE"
    echo "entorno-editoria: temporales en $tmp; base-win64@$EDITORIA_DIGEST_BASE_WIN64; base@$EDITORIA_DIGEST_BASE"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    echo "entorno-editoria: hay que cargarlo con 'source ./entorno-editoria.sh', no ejecutarlo." >&2
    exit 1
fi
_editoria_cargar
