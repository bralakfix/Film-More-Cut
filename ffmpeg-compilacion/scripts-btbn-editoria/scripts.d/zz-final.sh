#!/bin/bash

SCRIPT_SKIP="1"

ffbuild_depends() {
    echo libiconv
    echo zlib
    echo fribidi
    echo libxml2
    echo xz
    echo fonts
    echo amf
    echo dav1d
    echo ffnvcodec
    echo libass
    echo libmp3lame
    echo libopus
    echo libpng
    echo librsvg
    echo libvpx
    echo onevpl
    echo rubberband
    echo snappy
    echo vidstab
    echo x264
    echo x265
    echo zimg
}

ffbuild_enabled() {
    return 0
}

ffbuild_dockerfinal() {
    return 0
}

ffbuild_dockerdl() {
    return 0
}

ffbuild_dockerlayer() {
    return 0
}

ffbuild_dockerstage() {
    return 0
}

ffbuild_dockerbuild() {
    return 0
}

ffbuild_ldexeflags() {
    return 0
}
