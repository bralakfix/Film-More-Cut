#!/bin/bash
# Editor IA — protección obligatoria (ETAPA4 §16.8). La cargan download.sh, makeimage.sh y build.sh
# justo después de su "cd". Vuelve a hacer TODAS las comprobaciones de entorno-editoria.sh en cada
# ejecución: no se fía de que el usuario lo cargara antes ni de variables ya exportadas, y no hay
# ninguna variable para saltársela. Cualquier fallo detiene el script antes de hacer nada.

{ _editoria_xtrace="$-"; set +x; } 2>/dev/null

_editoria_guard_falla() {
    echo "editoria-guard: $(basename "$0") no se ejecuta: $*" >&2
    exit 1
}

# Ubicación de compilación (ETAPA4 §17.6–§17.8): solo dentro del sistema de archivos de Ubuntu (WSL).
# Se rechazan Git Bash (/d/…) y /mnt/<unidad>/…: son seguros respecto a C:, pero lentos (9P) para compilar.
# Va antes de cargar entorno-editoria.sh para que un rechazo no cree nada (ni siquiera .tmp).
[[ -n "${WSL_DISTRO_NAME:-}" ]] \
    || _editoria_guard_falla "hay que ejecutarlo dentro de Ubuntu (WSL), no desde Git Bash ni desde Windows"
case "$(pwd -P)" in
    /mnt/*) _editoria_guard_falla "la copia de trabajo está en $(pwd -P); debe estar en el sistema de archivos de Ubuntu (por ejemplo /home/<usuario>/build/ffmpeg-editoria/btbn), no en /mnt" ;;
esac

[[ -f ./entorno-editoria.sh ]] || _editoria_guard_falla "falta entorno-editoria.sh"
# Se carga en un contexto con "||": set -e del script no interrumpe las comprobaciones a medias.
source ./entorno-editoria.sh >&2 || _editoria_guard_falla "el entorno no es válido (motivo arriba)"

# Doble comprobación de lo que debe quedar exportado.
_editoria_tmp_esperado="$(pwd -P)/.tmp"
[[ "${TMPDIR:-}" == "$_editoria_tmp_esperado" && "${TMP:-}" == "$_editoria_tmp_esperado" && "${TEMP:-}" == "$_editoria_tmp_esperado" ]] \
    || _editoria_guard_falla "TMPDIR/TMP/TEMP no apuntan a $_editoria_tmp_esperado"
[[ -d "$TMPDIR" && -w "$TMPDIR" ]] || _editoria_guard_falla "$TMPDIR no existe o no se puede escribir"
[[ "${DOCKER_TAG_SUFFIX:-}" == "@$EDITORIA_DIGEST_BASE_WIN64" && "${DL_TAG_SUFFIX:-}" == "@$EDITORIA_DIGEST_BASE" ]] \
    || _editoria_guard_falla "las imágenes base no están fijadas por digest"
[[ "$EDITORIA_DIGEST_BASE_WIN64" =~ ^sha256:[0-9a-f]{64}$ && "$EDITORIA_DIGEST_BASE" =~ ^sha256:[0-9a-f]{64}$ ]] \
    || _editoria_guard_falla "digest con formato no válido"
unset _editoria_tmp_esperado

if [[ "$_editoria_xtrace" == *x* ]]; then unset _editoria_xtrace; set -x; else unset _editoria_xtrace; fi
