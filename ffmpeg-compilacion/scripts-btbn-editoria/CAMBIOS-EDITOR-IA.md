# Cambios del Editor IA sobre BtbN/FFmpeg-Builds

Esta carpeta es una **copia modificada** de BtbN/FFmpeg-Builds:
- **Origen:** https://github.com/BtbN/FFmpeg-Builds, commit `63ac3265b0789ea16c7b1f8351cd2ad195a28722` (árbol `f9c03d240e1ac632733fcb7e19afafc5e5dab6dc`), descargado el 2026-11-06.
- **Licencia:** MIT. Se conserva sin cambios el archivo `LICENSE` («Copyright 2020-2021 BtbN»). Los avisos de copyright y licencia de BtbN se mantienen en todos los archivos conservados.
- **Original intacto para comparar:** `../btbn-original/`, un clon de git en ese commit.
- **Auditoría completa:** `docs/auditoria-beta/ETAPA4-VARIANTE-WIN64-EDITORIA.md` del proyecto.

**Estado:** copia de trabajo para auditar. **No se ha usado en ninguna compilación.**

## Cambios aplicados (2026-11-06, autorizados por el usuario)
1. **Se retiran 95 scripts de `scripts.d/`**, cuyas bibliotecas no se compilan en la variante del editor. Lista y motivos abajo. Las carpetas que quedaron vacías también se retiran: `45-x11`, `47-vulkan`, `50-dvd`, `50-libcurl`, `50-libjxl`, `50-librist`, `50-lilv` y `50-vaapi`.
2. **`scripts.d/zz-final.sh`:** se quitan de `ffbuild_depends` las líneas de las etapas retiradas. No cambia ninguna otra línea. Quedan `libiconv zlib fribidi libxml2 xz fonts amf dav1d ffnvcodec libass libmp3lame libopus libpng librsvg libvpx onevpl rubberband snappy vidstab x264 x265 zimg`.

No se ha cambiado ningún repositorio ni commit de los 39 scripts conservados.

## Cambio aplicado (2026-11-06, segunda autorización): `scripts.d/50-vidstab.sh`
- **Origen del archivo:** `scripts.d/50-vidstab.sh` de BtbN en el commit `63ac3265b0789ea16c7b1f8351cd2ad195a28722` (898 B, SHA-256 `d857de89e32b1bb71b3c4f6034ee165414a8c645f0c585edbeb77cb63d792c96`; idéntico en `../btbn-original/` y en `../upstream/`).
- **Licencia:** MIT, la de BtbN (`LICENSE`, «Copyright 2020-2021 BtbN»). Nuestra modificación se publica bajo la misma licencia y el archivo no se distribuye sin ese aviso.
- **Modificación:** se añaden al final dos funciones, sin tocar las existentes ni el repositorio o commit de vid.stab (`e2445c4081658318223762a696eb1c645c2d7168`):
  - `ffbuild_ldflags()` → `-pthread`;
  - `ffbuild_libs()` → `-lgomp`.
- **Motivo:** vid.stab se compila con OpenMP (`-DUSE_OMP=ON`). En BtbN, `-lgomp` y `-pthread` llegaban a FFmpeg solo a través de `50-soxr.sh`, que esta variante no compila. Sin ellos el enlace estático de `libvidstab` fallaría o quedaría incompleto. Decisión: ETAPA3 §3.1.11.4.
- **Resultado:** SHA-256 `64fe367f9dee2498e51c925c1833f210f2c4f59153d5a62625161399dcf6cf04`; es la misma copia que `../scripts.d/50-vidstab.sh` y su diferencia es `../50-vidstab.patch`.
- **Estado:** integrado en la configuración; **no validado** hasta las pruebas P1–P8 de compilación y ejecución.

## Preparación definitiva (2026-11-06, tercera autorización: decisiones §11.2–§11.5 de ETAPA4)
Todos los cambios son a archivos de BtbN (MIT, se conserva `LICENSE`) o archivos nuevos bajo la misma licencia:

1. **`scripts.d/50-ffnvcodec.sh`** (modificado; original de BtbN en `63ac3265…`): `ffbuild_configure` emite `--enable-ffnvcodec --disable-cuda-llvm` en lugar de `--enable-cuda-llvm`, con un comentario. Motivo: los scripts añaden sus opciones después de la variante y anularían su `--disable-cuda-llvm`; el editor no usa los filtros CUDA y NVENC no los necesita (§11.2).
2. **`build.sh`** (modificado): FFmpeg se descarga por commit fijo en vez de `git clone --branch`:
   - antes del script interno, exige `FFMPEG_COMMIT` de 40 caracteres hexadecimales en minúscula y `FFMPEG_DESCRIBE` no vacío;
   - dentro: `git init`, `git config core.abbrev 10`, `fetch --filter=blob:none --no-tags` del commit y de la etiqueta `FFMPEG_BASE_TAG`, `checkout --detach`;
   - comprueba que `HEAD` es exactamente `FFMPEG_COMMIT`, que la etiqueta es antecesora y que `git describe --tags --always` es exactamente `FFMPEG_DESCRIBE`. Si algo no coincide, se detiene con error (ETAPA3 §3.1.12.1).
3. **`variants/win64-editoria.sh`** (nuevo): la variante del editor sobre `windows-install-static.sh` y `defaults-gpl.sh`, con las opciones aprobadas.
   - Sin `--disable-doc` (§11.3).
   - Con `--disable-vaapi` explícito (§11.5), FFmpeg `a35157abb96167fd7308edc92b55408d5bb084b0`, `FFMPEG_BASE_TAG=n8.1.3`, `FFMPEG_DESCRIBE=n8.1.3-34-ga35157abb9` y `LICENSE_FILE=COPYING.GPLv3`.
4. **brotli** (§11.4) y **vaapi** (§11.5): siguen fuera. Su retirada ya estaba aplicada en el cambio 1 del primer bloque y ahora está **confirmada** por el usuario.

Uso: `./makeimage.sh win64 editoria 8.1` y `./build.sh win64 editoria 8.1`. **No se ha ejecutado ninguna compilación.** Pruebas pendientes: V2–V4, P1–P8 y la batería de ETAPA3 §3.1.10.7. *(Orden sustituida el 2026-11-07: ver el bloque siguiente.)*

## Imágenes por digest y temporales en D: (2026-11-07, cuarta autorización: decisiones 1–3 de ETAPA4 §16.6)
1. **`download.sh`** (modificado, una línea más dos de comentario): la imagen `base` usa `${DL_TAG_SUFFIX-${DOCKER_TAG_SUFFIX:-}}` en lugar de `${DOCKER_TAG_SUFFIX:-}`. Sin `DL_TAG_SUFFIX` definida se comporta exactamente como el original. Motivo: `base` y `base-win64` tienen *digest* distintos y el original solo admite un sufijo para las dos (ETAPA4 §16.2, hallazgo 1).
2. **`entorno-editoria.sh`** (nuevo): se carga con `source` antes de cualquier script. Se niega a continuar (código 1, sin exportar nada) si la copia de trabajo no está en D:, si en WSL el disco de la distribución no está en D: o **no se puede leer** en el registro, si el disco de datos de Docker Desktop o el intercambio de WSL no están en D:, o si `mktemp` no crea en `<copia>/.tmp`. Si todo es correcto, exporta `TMPDIR`, `TMP` y `TEMP` a `<copia>/.tmp` y fija las imágenes:
   - `DOCKER_TAG_SUFFIX=@sha256:4e953757f189eca1bd70a29831af35a0d7b6f5c783939179fabafff64ea82f0d` (`base-win64`, `FROM` de `generate.sh`);
   - `DL_TAG_SUFFIX=@sha256:f157b2efe6aa897175b86902f51f743c32ce6194e228b0f5bb32b3f967c3e148` (`base`, `download.sh`).
3. **Orden de uso corregida** (hallazgo 3): `source ./entorno-editoria.sh && QUICKBUILD=1 ./makeimage.sh win64 editoria 8.1`, y después `./build.sh win64 editoria 8.1` en la misma sesión. Sin `QUICKBUILD=1`, `makeimage.sh` reconstruiría en local las imágenes base (GCC con crosstool-ng de su rama principal).

Pruebas: ETAPA4 §16.7. **No se ha descargado ninguna imagen ni compilado nada.**

## Protección obligatoria (2026-11-07, quinta autorización; ETAPA4 §16.8–§16.9)
Aplicado tal cual el diff revisado `propuesta/proteccion-obligatoria.diff`:
1. **`util/editoria-guard.sh`** (nuevo). `download.sh`, `makeimage.sh` y `build.sh` lo cargan en la línea siguiente a su `cd`, antes de hacer nada.
   - Vuelve a ejecutar `entorno-editoria.sh` completo en cada ejecución y comprueba `TMPDIR`/`TMP`/`TEMP` y los dos *digest*.
   - Cualquier fallo hace `exit 1`, y no hay ninguna variable para saltárselo.
2. **`makeimage.sh`**: exige `QUICKBUILD=1`.
3. **`entorno-editoria.sh`**: comprueba la existencia real de `ext4.vhdx` (WSL) y de `docker_data.vhdx` en D:, que no quede un `docker_data.vhdx` en la ubicación por defecto de C: y, dentro de WSL, el `swap.vhdx` en D:.
4. **`download.sh`**: `${DL_TAG_SUFFIX:-${DOCKER_TAG_SUFFIX:-}}`; una variable vacía se trata igual que una ausente, como en el original.

Consecuencia: los tres scripts **solo** funcionan en este equipo con la copia, Docker, WSL y el intercambio en D:. Hasta el traslado se niegan a ejecutarse. Uso: `QUICKBUILD=1 ./makeimage.sh win64 editoria 8.1` y después `./build.sh win64 editoria 8.1`; ya no hace falta cargar antes `entorno-editoria.sh`, aunque se puede.

## Reproducibilidad sin red (2026-11-07, autorizado; ETAPA4 §20)
1. **`scripts.d/45-fonts/25-freetype.sh` y `50-freetype.sh`**: nuevo `ffbuild_dockerdl` que, tras `default_dl .`, descarga el submódulo `subprojects/dlg` (`git submodule update --init --depth=1`) y comprueba que está en `395ccad2c1e0daae535c4d20bb0a3f2424648e17` (fijado por el *gitlink* de freetype). Así `autogen.sh` lo encuentra y no lo clona al compilar. dlg: BSL-1.0, https://github.com/nyorain/dlg. Cambia el `DLHASH` de las dos etapas (nuevo `723dcd8f…`).
2. **`scripts.d/50-dav1d.sh`**: `-Denable_tests=false`. No se compilan las pruebas de dav1d (no se instalaban) y meson ya no descarga `checkasm`.
3. **`util/vars.sh`**: `ffbuild_dockerstage` genera `RUN --network=none …`. Las 36 etapas de compilación se ejecutan sin red; todo lo necesario viene de `.cache/downloads`.

Pendiente: ~~`propuesta/conservar-fuente-ffmpeg.diff`~~ aplicado en el bloque siguiente.

## Conservación de la fuente de FFmpeg en `build.sh` (2026-11-07, autorizado; ETAPA4 §22)
Aplicado `propuesta/conservar-fuente-ffmpeg.diff`, con una corrección de una línea:
1. **No se borra nada:** si ya existe `ffbuild/`, se detiene en lugar de hacer `rm -rf ffbuild`; al terminar ya no se borra `ffbuild/` (tampoco con `FFBUILD_OUTPUT_DIR`).
2. **Antes de `configure`**, dentro del contenedor y con `set -o pipefail`, se guardan en `ffbuild/fuente/`:
   - `ffmpeg-<describe>-<commit>.tar.xz` (`git archive HEAD`);
   - `parches-aplicados.diff`;
   - `estado-git.txt`;
   - `origen.txt`;
   - `configuracion/entorno.txt`.
3. **Después de `configure`:** `config.mak`, `config.log`, `config.h` y `config_components.h` → `fuente/configuracion/`.
4. **En el anfitrión:**
   - `build-interno.sh`;
   - `imagen.txt` (Id y *digest*);
   - `Dockerfile`;
   - `scripts-btbn-editoria.tar.xz`;
   - `SHA256SUMS`.
   - Todo se copia a `artifacts/<nombre>-fuente/`.
5. **Defecto de la propuesta, corregido** (`parteB/correccion-tar.diff`): la línea de `tar` tenía un `
` literal en lugar de una continuación de línea. Lo introdujo Claude al preparar la propuesta. `tar` recibía un argumento `n` y fallaba, y en una compilación real `build.sh` se habría detenido tras compilar, antes de `SHA256SUMS` y del empaquetado. Lo detectó la prueba simulada (`parteB/prueba-simulada.sh`): 15/19 antes de corregir y **19/19** después.

`build.sh`: SHA-256 `d4357747f707009589da81c852d45fdae0629f1f135dcdf0e5cf66e6a90a606e` (antes `957c7e52…`, respaldo en `parteB/build.sh.antes-parteB`).

## Se conservan aunque solo los usaban scripts retirados
`patches/aom/` y `patches/aribb24/`: no se descargan ni se aplican. Se dejan por no tocar más archivos de los autorizados.

## Scripts retirados y motivo
| # | Script retirado | Motivo |
|---|---|---|
| 1 | `scripts.d/25-gmp.sh` | Solo para cifrado RTMP: red (sin red, §3.1.10.5); además obligaría a GPL v3 por sí misma |
| 2 | `scripts.d/25-libogg.sh` | Dependencia exclusiva de libvorbis, theora y openmpt (retiradas) |
| 3 | `scripts.d/25-openssl.sh` | TLS/red (sin red, §3.1.10.5); dependencia de libssh, srt, libcurl y libaribcaption (retiradas) |
| 4 | `scripts.d/45-brotli.sh` | Ninguna etapa conservada lo pide (solo libjxl y libcurl). **Ver §11.4: corrige §3.1.11.2; confirmar** |
| 5 | `scripts.d/45-lcms2.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas»); dependencia de libjxl y libplacebo (retiradas) |
| 6 | `scripts.d/45-libudfread.sh` | Dependencia exclusiva de libbluray (retirada) |
| 7 | `scripts.d/45-libvorbis.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (decodificador Vorbis nativo, §3.1.11.6) |
| 8 | `scripts.d/45-opencl.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (filtros OpenCL) |
| 9 | `scripts.d/45-pulseaudio.sh` | Solo Linux: inactivo en win64 |
| 10 | `scripts.d/45-vmaf.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (métrica de calidad) |
| 11 | `scripts.d/45-x11/10-xcbproto.sh` | Solo Linux: inactivo en win64 (X11) |
| 12 | `scripts.d/45-x11/10-xproto.sh` | Solo Linux: inactivo en win64 (X11) |
| 13 | `scripts.d/45-x11/10-xtrans.sh` | Solo Linux: inactivo en win64 (X11) |
| 14 | `scripts.d/45-x11/20-libxau.sh` | Solo Linux: inactivo en win64 (X11) |
| 15 | `scripts.d/45-x11/30-libxcb.sh` | Solo Linux: inactivo en win64 (X11) |
| 16 | `scripts.d/45-x11/40-libx11.sh` | Solo Linux: inactivo en win64 (X11) |
| 17 | `scripts.d/45-x11/50-libxext.sh` | Solo Linux: inactivo en win64 (X11) |
| 18 | `scripts.d/45-x11/50-libxfixes.sh` | Solo Linux: inactivo en win64 (X11) |
| 19 | `scripts.d/45-x11/50-libxi.sh` | Solo Linux: inactivo en win64 (X11) |
| 20 | `scripts.d/45-x11/50-libxinerama.sh` | Solo Linux: inactivo en win64 (X11) |
| 21 | `scripts.d/45-x11/50-libxrender.sh` | Solo Linux: inactivo en win64 (X11) |
| 22 | `scripts.d/45-x11/50-libxscrnsaver.sh` | Solo Linux: inactivo en win64 (X11) |
| 23 | `scripts.d/45-x11/50-libxxf86vm.sh` | Solo Linux: inactivo en win64 (X11) |
| 24 | `scripts.d/45-x11/60-libglvnd.sh` | Solo Linux: inactivo en win64 (X11) |
| 25 | `scripts.d/45-x11/60-libxcursor.sh` | Solo Linux: inactivo en win64 (X11) |
| 26 | `scripts.d/45-x11/60-libxrandr.sh` | Solo Linux: inactivo en win64 (X11) |
| 27 | `scripts.d/45-x11/60-libxv.sh` | Solo Linux: inactivo en win64 (X11) |
| 28 | `scripts.d/45-x11/99-finalize.sh` | Solo Linux: inactivo en win64 (X11) |
| 29 | `scripts.d/45-xxhash.sh` | Dependencia exclusiva de libplacebo (retirada) |
| 30 | `scripts.d/45-zstd.sh` | Dependencia exclusiva de libcurl (retirada) |
| 31 | `scripts.d/47-vulkan/40-vulkan-headers.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (Vulkan; `--disable-vulkan`) |
| 32 | `scripts.d/47-vulkan/45-vulkan-loader.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (Vulkan; `--disable-vulkan`) |
| 33 | `scripts.d/47-vulkan/50-shaderc.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (Vulkan; `--disable-vulkan`) |
| 34 | `scripts.d/47-vulkan/55-spirv-cross.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (Vulkan; `--disable-vulkan`) |
| 35 | `scripts.d/47-vulkan/60-spirv-headers.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (Vulkan; `--disable-vulkan`) |
| 36 | `scripts.d/47-vulkan/99-enable.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (Vulkan; `--disable-vulkan`) |
| 37 | `scripts.d/50-aom.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (codificar AV1) |
| 38 | `scripts.d/50-avisynth.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos externos) |
| 39 | `scripts.d/50-chromaprint.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (huellas de audio) |
| 40 | `scripts.d/50-davs2.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (AVS2) |
| 41 | `scripts.d/50-dvd/30-libdvdcss.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (DVD) |
| 42 | `scripts.d/50-dvd/40-libdvdread.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (DVD) |
| 43 | `scripts.d/50-dvd/50-libdvdnav.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (DVD) |
| 44 | `scripts.d/50-fdk-aac.sh` | Nunca se activa: solo en variantes `nonfree` |
| 45 | `scripts.d/50-frei0r.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos externos) |
| 46 | `scripts.d/50-gme.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (música de videoconsolas) |
| 47 | `scripts.d/50-kvazaar.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (codificar HEVC) |
| 48 | `scripts.d/50-lcevcdec.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (LCEVC) |
| 49 | `scripts.d/50-libaribb24.sh` | Retirada por decisión del 2026-11-06 (ARIB) |
| 50 | `scripts.d/50-libaribcaption.sh` | Retirada por decisión del 2026-11-06 (ARIB) |
| 51 | `scripts.d/50-libbluray.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (discos) |
| 52 | `scripts.d/50-libcurl/40-libpsl.sh` | Red; además inactivo con FFmpeg 8.1 (`ffver <= 900`) |
| 53 | `scripts.d/50-libcurl/40-nghttp2.sh` | Red; además inactivo con FFmpeg 8.1 (`ffver <= 900`) |
| 54 | `scripts.d/50-libcurl/40-nghttp3.sh` | Red; además inactivo con FFmpeg 8.1 (`ffver <= 900`) |
| 55 | `scripts.d/50-libcurl/40-ngtcp2.sh` | Red; además inactivo con FFmpeg 8.1 (`ffver <= 900`) |
| 56 | `scripts.d/50-libcurl/50-libcurl.sh` | Red; además inactivo con FFmpeg 8.1 (`ffver <= 900`) |
| 57 | `scripts.d/50-libjxl/50-libjxl.sh` | Retirada por decisión del 2026-11-06 (JPEG XL) |
| 58 | `scripts.d/50-libplacebo.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (filtros Vulkan) |
| 59 | `scripts.d/50-librist/40-mbedtls.sh` | Red (sin red, §3.1.10.5) |
| 60 | `scripts.d/50-librist/50-librist.sh` | Red (sin red, §3.1.10.5) |
| 61 | `scripts.d/50-libssh.sh` | Red (sin red, §3.1.10.5) |
| 62 | `scripts.d/50-libtheora.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (Theora) |
| 63 | `scripts.d/50-libwebp.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (solo codificadores; leer WebP es nativo, §3.1.11.6) |
| 64 | `scripts.d/50-libzmq.sh` | Red (sin red, §3.1.10.5) |
| 65 | `scripts.d/50-lilv/96-lv2.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos LV2) |
| 66 | `scripts.d/50-lilv/96-serd.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos LV2) |
| 67 | `scripts.d/50-lilv/96-zix.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos LV2) |
| 68 | `scripts.d/50-lilv/97-sord.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos LV2) |
| 69 | `scripts.d/50-lilv/98-sratom.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos LV2) |
| 70 | `scripts.d/50-lilv/99-lilv.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos LV2) |
| 71 | `scripts.d/50-openal.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (dispositivo de audio) |
| 72 | `scripts.d/50-openapv.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (APV) |
| 73 | `scripts.d/50-opencore-amr.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (decodificadores AMR nativos, §3.1.11.6) |
| 74 | `scripts.d/50-openh264.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (H.264 alternativo) |
| 75 | `scripts.d/50-openjpeg.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (JPEG 2000 nativo, §3.1.11.6) |
| 76 | `scripts.d/50-openmpt.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (módulos de música) |
| 77 | `scripts.d/50-rav1e.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (codificar AV1) |
| 78 | `scripts.d/50-schannel.sh` | TLS de Windows/red (sin red, §3.1.10.5) |
| 79 | `scripts.d/50-sdl.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (ffplay y salida SDL) |
| 80 | `scripts.d/50-soxr.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas»); su `-lgomp` pasa a vid.stab (§3.1.11.4) |
| 81 | `scripts.d/50-srt.sh` | Red (sin red, §3.1.10.5) |
| 82 | `scripts.d/50-svtav1.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (codificar AV1) |
| 83 | `scripts.d/50-twolame.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (MP2) |
| 84 | `scripts.d/50-uavs3d.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (AVS3) |
| 85 | `scripts.d/50-vaapi/30-libpciaccess.sh` | Solo Linux: inactivo en win64 |
| 86 | `scripts.d/50-vaapi/40-libdrm.sh` | Solo Linux: inactivo en win64 |
| 87 | `scripts.d/50-vaapi/50-libva.sh` | VA-API (libva). El binario actual lo incluye, pero el editor no lo usa. **Ver §11.5: confirmar** |
| 88 | `scripts.d/50-vaapi/99-finalize.sh` | VA-API (libva). El binario actual lo incluye, pero el editor no lo usa. **Ver §11.5: confirmar** |
| 89 | `scripts.d/50-vapoursynth.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (complementos externos) |
| 90 | `scripts.d/50-vvenc.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (VVC) |
| 91 | `scripts.d/50-whisper.sh` | Nunca se activa: `ffbuild_enabled` devuelve siempre -1 |
| 92 | `scripts.d/50-xavs2.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (AVS2) |
| 93 | `scripts.d/50-xvid.sh` | No la usa el editor (ETAPA3 §3.1.10.2, «No utilizadas») (MPEG-4 ASP) |
| 94 | `scripts.d/50-zvbi.sh` | Retirada por decisión del 2026-11-06 (teletexto) |
| 95 | `scripts.d/55-rustdedup.sh` | Solo actúa con rav1e y librsvg a la vez; rav1e se retira |
