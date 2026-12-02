#!/bin/bash

SCRIPT_REPO="https://gitlab.freedesktop.org/freetype/freetype.git"
SCRIPT_COMMIT="d333439633039de426f943f28a2926c7f97b5ae5"

ffbuild_enabled() {
    return 0
}

# Editor IA (ETAPA4 §20): dlg (BSL-1.0) se descarga aquí, fijado por el gitlink de freetype, para que
# autogen.sh no lo clone durante la compilación, que ahora se hace sin red (RUN --network=none).
ffbuild_dockerdl() {
    default_dl .
    echo "git submodule update --init --depth=1 subprojects/dlg"
    echo "test \"\$(git -C subprojects/dlg rev-parse HEAD)\" = 395ccad2c1e0daae535c4d20bb0a3f2424648e17"
}

ffbuild_dockerbuild() {
    ./autogen.sh

    local myconf=(
        --prefix="$FFBUILD_PREFIX"
        --disable-shared
        --enable-static
    )

    if [[ $TARGET == win* || $TARGET == linux* ]]; then
        myconf+=(
            --host="$FFBUILD_TOOLCHAIN"
        )
    else
        echo "Unknown target"
        return -1
    fi

    ./configure "${myconf[@]}"
    make -j$(nproc)
    make install DESTDIR="$FFBUILD_DESTDIR"

    echo "Libs.private: -lharfbuzz" >> "$FFBUILD_DESTPREFIX"/lib/pkgconfig/freetype2.pc
}

ffbuild_configure() {
    echo --enable-libfreetype
}

ffbuild_unconfigure() {
    echo --disable-libfreetype
}
