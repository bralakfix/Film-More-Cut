#!/bin/bash
set -xe
shopt -s globstar
cd "$(dirname "$0")"
source util/editoria-guard.sh  # Editor IA: protección obligatoria (ETAPA4 §16.8)
source util/vars.sh

source "variants/${TARGET}-${VARIANT}.sh"

for addin in ${ADDINS[*]}; do
    source "addins/${addin}.sh"
done

if docker info -f "{{println .SecurityOptions}}" | grep rootless >/dev/null 2>&1; then
    UIDARGS=()
else
    UIDARGS=( -u "$(id -u):$(id -g)" )
fi

# Editor IA (ETAPA4 §20): no se borra ninguna compilación anterior; si existe ffbuild/, se detiene.
if [[ -e ffbuild ]]; then
    echo "build.sh: ya existe ffbuild/ de una compilación anterior; muévalo o bórrelo (con autorización) antes de compilar." >&2
    exit 1
fi
mkdir ffbuild

FFMPEG_REPO="${FFMPEG_REPO:-https://github.com/FFmpeg/FFmpeg.git}"
FFMPEG_REPO="${FFMPEG_REPO_OVERRIDE:-$FFMPEG_REPO}"
GIT_BRANCH="${GIT_BRANCH:-master}"
GIT_BRANCH="${GIT_BRANCH_OVERRIDE:-$GIT_BRANCH}"

if ! [[ "${FFMPEG_COMMIT:-}" =~ ^[0-9a-f]{40}$ ]]; then
    echo "FFMPEG_COMMIT debe ser el hash completo (40 caracteres) del commit de FFmpeg" >&2
    exit 1
fi
if [[ -z "${FFMPEG_DESCRIBE:-}" ]]; then
    echo "FFMPEG_DESCRIBE debe indicar la versión esperada de FFmpeg (salida de git describe)" >&2
    exit 1
fi

BUILD_SCRIPT="$(mktemp)"
trap "rm -f -- '$BUILD_SCRIPT'" EXIT

RPATH_LDEXEFLAGS=''
if [[ $TARGET == linux* && $VARIANT == *shared* ]]; then
    RPATH_LDEXEFLAGS=' -Wl,-rpath,\\\$\$ORIGIN/../lib'
fi

cat <<EOF >"$BUILD_SCRIPT"
    set -xe
    cd /ffbuild
    rm -rf ffmpeg prefix

    mkdir ffmpeg
    cd ffmpeg
    git init -q
    git config core.abbrev 10
    git remote add origin '$FFMPEG_REPO'
    # Commit fijo y etiqueta base; la rama release/8.1 no se usa.
    git fetch --filter=blob:none --no-tags origin '$FFMPEG_COMMIT' 'refs/tags/$FFMPEG_BASE_TAG:refs/tags/$FFMPEG_BASE_TAG'
    git -c advice.detachedHead=false checkout --detach '$FFMPEG_COMMIT'
    test "\$(git rev-parse HEAD)" = '$FFMPEG_COMMIT'
    git merge-base --is-ancestor '$FFMPEG_BASE_TAG' HEAD
    FFMPEG_DESCRIBE_GOT="\$(git describe --tags --always)"
    if [ "\$FFMPEG_DESCRIBE_GOT" != '$FFMPEG_DESCRIBE' ]; then
        echo "Versión de FFmpeg inesperada: obtenida '\$FFMPEG_DESCRIBE_GOT', esperada '$FFMPEG_DESCRIBE'" >&2
        exit 1
    fi

    # Editor IA (ETAPA4 §20): fuente exacta y origen, guardados ANTES de configurar y compilar.
    mkdir -p /ffbuild/fuente/configuracion
    set -o pipefail   # que un fallo de git archive no quede oculto tras xz
    git archive --format=tar --prefix='ffmpeg-$FFMPEG_DESCRIBE/' HEAD | xz -T0 -9 > '/ffbuild/fuente/ffmpeg-$FFMPEG_DESCRIBE-$FFMPEG_COMMIT.tar.xz'
    git diff --binary HEAD > /ffbuild/fuente/parches-aplicados.diff
    git status --porcelain --untracked-files=all > /ffbuild/fuente/estado-git.txt
    {
        echo "repositorio=$FFMPEG_REPO"
        echo "commit=\$(git rev-parse HEAD)"
        echo "describe=\$FFMPEG_DESCRIBE_GOT"
        echo "etiqueta_base=$FFMPEG_BASE_TAG \$(git rev-parse '$FFMPEG_BASE_TAG^{commit}')"
        echo "fecha_commit=\$(git show -s --format=%cI HEAD)"
        echo "fecha_compilacion=\$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    } > /ffbuild/fuente/origen.txt
    env | grep -E '^(FF_|FFBUILD_|FFVER=|TARGET=|VARIANT=|ADDINS_STR=|CC=|CXX=|AR=|RANLIB=|NM=|LD=|CFLAGS=|CXXFLAGS=|LDFLAGS=|PKG_CONFIG)' | sort > /ffbuild/fuente/configuracion/entorno.txt

    ./configure --prefix=/ffbuild/prefix --pkg-config-flags="--static" \$FFBUILD_TARGET_FLAGS \$FF_CONFIGURE \
        --extra-cflags="\$FF_CFLAGS" --extra-cxxflags="\$FF_CXXFLAGS" --extra-libs="\$FF_LIBS" \
        --extra-ldflags="\$FF_LDFLAGS" --extra-ldexeflags="\$FF_LDEXEFLAGS"'$RPATH_LDEXEFLAGS' \
        --cc="\$CC" --cxx="\$CXX" --ar="\$AR" --ranlib="\$RANLIB" --nm="\$NM" \
        --extra-version="\$(date +%Y%m%d)" || { cat ffbuild/config.log; exit 1; }
    # Editor IA (ETAPA4 §20): configuración exacta resultante (incluye la orden de configure en config.h).
    cp ffbuild/config.mak ffbuild/config.log config.h config_components.h /ffbuild/fuente/configuracion/
    make -j\$(nproc) V=1
    make install install-doc
EOF

[[ -t 1 ]] && TTY_ARG="-t" || TTY_ARG=""

docker run --rm -i $TTY_ARG "${UIDARGS[@]}" -v "$PWD/ffbuild":/ffbuild -v "$BUILD_SCRIPT":/build.sh "$IMAGE" bash /build.sh

# Editor IA (ETAPA4 §20): todo lo necesario para reproducir la compilación, junto a la fuente.
cp "$BUILD_SCRIPT" ffbuild/fuente/build-interno.sh
docker image inspect "$IMAGE" --format '{{.Id}} {{.RepoDigests}}' > ffbuild/fuente/imagen.txt
[[ -f Dockerfile ]] && cp Dockerfile ffbuild/fuente/Dockerfile
tar --exclude=./.tmp --exclude=./.cache --exclude=./ffbuild --exclude=./artifacts --exclude=./Dockerfile \
    -cJf ffbuild/fuente/scripts-btbn-editoria.tar.xz .
(cd ffbuild/fuente && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)

if [[ -n "$FFBUILD_OUTPUT_DIR" ]]; then
    mkdir -p "$FFBUILD_OUTPUT_DIR"
    package_variant ffbuild/prefix "$FFBUILD_OUTPUT_DIR"
    [[ -n "$LICENSE_FILE" ]] && cp "ffbuild/ffmpeg/$LICENSE_FILE" "$FFBUILD_OUTPUT_DIR/LICENSE.txt"
    cp -a ffbuild/fuente "$FFBUILD_OUTPUT_DIR/fuente"   # Editor IA (ETAPA4 §20): ffbuild/ se conserva
    exit 0
fi

mkdir -p artifacts
ARTIFACTS_PATH="$PWD/artifacts"
BUILD_NAME="ffmpeg-$(./ffbuild/ffmpeg/ffbuild/version.sh ffbuild/ffmpeg)-${TARGET}-${VARIANT}${ADDINS_STR:+-}${ADDINS_STR}"

mkdir -p "ffbuild/pkgroot/$BUILD_NAME"
package_variant ffbuild/prefix "ffbuild/pkgroot/$BUILD_NAME"

[[ -n "$LICENSE_FILE" ]] && cp "ffbuild/ffmpeg/$LICENSE_FILE" "ffbuild/pkgroot/$BUILD_NAME/LICENSE.txt"

cd ffbuild/pkgroot
if [[ "${TARGET}" == win* ]]; then
    OUTPUT_FNAME="${BUILD_NAME}.zip"
    docker run --rm -i $TTY_ARG "${UIDARGS[@]}" -v "${ARTIFACTS_PATH}":/out -v "${PWD}/${BUILD_NAME}":"/${BUILD_NAME}" -w / "$IMAGE" zip -9 -r "/out/${OUTPUT_FNAME}" "$BUILD_NAME"
else
    OUTPUT_FNAME="${BUILD_NAME}.tar.xz"
    docker run --rm -i $TTY_ARG "${UIDARGS[@]}" -v "${ARTIFACTS_PATH}":/out -v "${PWD}/${BUILD_NAME}":"/${BUILD_NAME}" -w / "$IMAGE" tar -I "xz -T0" -cf "/out/${OUTPUT_FNAME}" "$BUILD_NAME"
fi
cd -

# Editor IA (ETAPA4 §20): ffbuild/ (fuente, objetos y prefix) se conserva; la fuente se copia junto al artefacto.
cp -a ffbuild/fuente "${ARTIFACTS_PATH}/${BUILD_NAME}-fuente"
echo "build.sh: ffbuild/ se conserva; fuente y datos de reproducción en artifacts/${BUILD_NAME}-fuente" >&2

if [[ -n "$GITHUB_ACTIONS" ]]; then
    echo "build_name=${BUILD_NAME}" >> "$GITHUB_OUTPUT"
    echo "${OUTPUT_FNAME}" > "${ARTIFACTS_PATH}/${TARGET}-${VARIANT}${ADDINS_STR:+-}${ADDINS_STR}.txt"
fi
