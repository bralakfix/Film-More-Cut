#!/bin/bash
# Variante del Editor IA (archivo nuevo, no existe en BtbN; MIT como el resto de estos scripts, ver LICENSE).
# Base: BtbN/FFmpeg-Builds 63ac3265b0789ea16c7b1f8351cd2ad195a28722. Decisiones: docs/auditoria-beta/
# ETAPA3-INSTALADOR-COMPLETO.md §3.1.10–§3.1.12 y ETAPA4-VARIANTE-WIN64-EDITORIA.md §11 y §15 (2026-11-06).
# Uso: ./makeimage.sh win64 editoria 8.1  y  ./build.sh win64 editoria 8.1
# El complemento 8.1 es obligatorio: da FFVER=801 (p. ej. cabeceras NVENC del SDK 13.0). Su GIT_BRANCH no se usa,
# porque build.sh descarga el commit fijo FFMPEG_COMMIT.

source "$(dirname "$BASH_SOURCE")"/windows-install-static.sh
source "$(dirname "$BASH_SOURCE")"/defaults-gpl.sh   # --enable-gpl --enable-version3 --disable-debug; COPYING.GPLv3

# Los scripts de scripts.d añaden sus opciones DESPUÉS de estas y en configure gana la última: aquí solo va
# lo que ningún script vuelve a activar. Sin --disable-doc: el empaquetado de BtbN copia share/doc (§11.3).
# Sin red (§3.1.10.5). schannel se detecta solo en Windows: se desactiva de forma explícita.
FF_CONFIGURE+=" --disable-network --disable-schannel"
# Solo ffmpeg y ffprobe; solo el dispositivo de entrada lavfi; ningún dispositivo de salida.
FF_CONFIGURE+=" --disable-ffplay --disable-indevs --enable-indev=lavfi --disable-outdevs"
# Aceleraciones que el editor no usa (NVENC/AMF/QSV no las necesitan). cuda-llvm: 50-ffnvcodec.sh también
# emite --disable-cuda-llvm (§11.2). vaapi: libva no se compila (§11.5); explícito por claridad.
FF_CONFIGURE+=" --disable-vulkan --disable-opencl --disable-cuda-llvm --disable-vaapi"
# Bibliotecas exigidas: si alguna faltara, configure falla en vez de compilar sin ella.
FF_CONFIGURE+=" --enable-libx264 --enable-libx265 --enable-libvpx --enable-libopus --enable-libmp3lame"
FF_CONFIGURE+=" --enable-libass --enable-libfreetype --enable-libharfbuzz --enable-libfribidi --enable-fontconfig"
FF_CONFIGURE+=" --enable-libvidstab --enable-librubberband --enable-libzimg --enable-libdav1d --enable-librsvg --enable-libsnappy"
FF_CONFIGURE+=" --enable-ffnvcodec --enable-nvenc --enable-amf --enable-libvpl"
FF_CONFIGURE+=" --enable-zlib --enable-lzma --enable-iconv"
# Retirados por decisión del 2026-11-06 (teletexto, ARIB, JPEG XL): explícito aunque sus scripts ya no existan.
FF_CONFIGURE+=" --disable-libzvbi --disable-libaribb24 --disable-libaribcaption --disable-libjxl"
# DASH e IMF (únicos usos de libxml2 en FFmpeg), decisión independiente del 2026-11-06 (§3.1.12.2).
FF_CONFIGURE+=" --disable-demuxer=dash --disable-demuxer=imf"
# OpenMP de vid.stab: -lgomp y -pthread los aporta nuestro scripts.d/50-vidstab.sh (§3.1.11.4); soxr no se compila.

# FFmpeg fijado (decisión del 2026-11-06): hash completo, nunca la rama release/8.1. build.sh comprueba
# el hash, HEAD, que la etiqueta base sea antecesora y que git describe (core.abbrev 10) dé exactamente FFMPEG_DESCRIBE.
FFMPEG_COMMIT="a35157abb96167fd7308edc92b55408d5bb084b0"
FFMPEG_BASE_TAG="n8.1.3"   # solo para que version.sh dé n8.1.3-34-g…; debe ser antecesora del commit
FFMPEG_DESCRIBE="n8.1.3-34-ga35157abb9"   # salida exacta esperada de git describe
LICENSE_FILE="COPYING.GPLv3"
