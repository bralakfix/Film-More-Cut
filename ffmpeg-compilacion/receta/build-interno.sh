    set -xe
    cd /ffbuild
    rm -rf ffmpeg prefix

    mkdir ffmpeg
    cd ffmpeg
    git init -q
    git config core.abbrev 10
    git remote add origin 'https://github.com/FFmpeg/FFmpeg.git'
    # Commit fijo y etiqueta base; la rama release/8.1 no se usa.
    git fetch --filter=blob:none --no-tags origin 'a35157abb96167fd7308edc92b55408d5bb084b0' 'refs/tags/n8.1.3:refs/tags/n8.1.3'
    git -c advice.detachedHead=false checkout --detach 'a35157abb96167fd7308edc92b55408d5bb084b0'
    test "$(git rev-parse HEAD)" = 'a35157abb96167fd7308edc92b55408d5bb084b0'
    git merge-base --is-ancestor 'n8.1.3' HEAD
    FFMPEG_DESCRIBE_GOT="$(git describe --tags --always)"
    if [ "$FFMPEG_DESCRIBE_GOT" != 'n8.1.3-34-ga35157abb9' ]; then
        echo "Versión de FFmpeg inesperada: obtenida '$FFMPEG_DESCRIBE_GOT', esperada 'n8.1.3-34-ga35157abb9'" >&2
        exit 1
    fi

    # Editor IA (ETAPA4 §20): fuente exacta y origen, guardados ANTES de configurar y compilar.
    mkdir -p /ffbuild/fuente/configuracion
    set -o pipefail   # que un fallo de git archive no quede oculto tras xz
    git archive --format=tar --prefix='ffmpeg-n8.1.3-34-ga35157abb9/' HEAD | xz -T0 -9 > '/ffbuild/fuente/ffmpeg-n8.1.3-34-ga35157abb9-a35157abb96167fd7308edc92b55408d5bb084b0.tar.xz'
    git diff --binary HEAD > /ffbuild/fuente/parches-aplicados.diff
    git status --porcelain --untracked-files=all > /ffbuild/fuente/estado-git.txt
    {
        echo "repositorio=https://github.com/FFmpeg/FFmpeg.git"
        echo "commit=$(git rev-parse HEAD)"
        echo "describe=$FFMPEG_DESCRIBE_GOT"
        echo "etiqueta_base=n8.1.3 $(git rev-parse 'n8.1.3^{commit}')"
        echo "fecha_commit=$(git show -s --format=%cI HEAD)"
        echo "fecha_compilacion=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    } > /ffbuild/fuente/origen.txt
    env | grep -E '^(FF_|FFBUILD_|FFVER=|TARGET=|VARIANT=|ADDINS_STR=|CC=|CXX=|AR=|RANLIB=|NM=|LD=|CFLAGS=|CXXFLAGS=|LDFLAGS=|PKG_CONFIG)' | sort > /ffbuild/fuente/configuracion/entorno.txt

    ./configure --prefix=/ffbuild/prefix --pkg-config-flags="--static" $FFBUILD_TARGET_FLAGS $FF_CONFIGURE         --extra-cflags="$FF_CFLAGS" --extra-cxxflags="$FF_CXXFLAGS" --extra-libs="$FF_LIBS"         --extra-ldflags="$FF_LDFLAGS" --extra-ldexeflags="$FF_LDEXEFLAGS"''         --cc="$CC" --cxx="$CXX" --ar="$AR" --ranlib="$RANLIB" --nm="$NM"         --extra-version="$(date +%Y%m%d)" || { cat ffbuild/config.log; exit 1; }
    # Editor IA (ETAPA4 §20): configuración exacta resultante (incluye la orden de configure en config.h).
    cp ffbuild/config.mak ffbuild/config.log config.h config_components.h /ffbuild/fuente/configuracion/
    make -j$(nproc) V=1
    make install install-doc
