# Licencias

Revisión de las licencias de todo lo que lleva el editor y su instalador (Fase 8). El inventario completo y exacto de paquetes está en [licencias-inventario.md](licencias-inventario.md), que se genera con `scripts\gen_licenses.py` a partir de los metadatos de lo instalado.

**Licencia pública del proyecto:** **GNU GPL v3** ([LICENSE](../LICENSE), incluida como `LICENSE.txt` en la carpeta `docs\` del instalador). Al publicar el instalador en GitHub Releases se cumplen las obligaciones de redistribución descritas abajo (GPL v3 §4–§6).

## Resumen

| Componente | Licencia | ¿Qué implica? |
|---|---|---|
| **Código del editor** (`vedit_core`, `vedit_engine`, `vedit_ai`, `vedit_backend`, interfaz, plugins incluidos, plantillas) | **GNU GPL v3** ([LICENSE](../LICENSE)) | Software libre copyleft. Los efectos, transiciones, plantillas y estilos incluidos son originales de este proyecto. |
| **FFmpeg** (`tools\ffmpeg`, **compilación propia** `win64-editoria`, versión `n8.1.3-34-ga35157abb9`) | **GPL v3** (`--enable-gpl --enable-version3`; lleva x264, x265 y rubberband, GPL-2.0+, enlazadas de forma estática) | Es un programa aparte que el editor ejecuta; el texto de la licencia está en `tools\ffmpeg\LICENSE.txt`. Procedencia, configuración, bibliotecas y fuente: ver [FFmpeg: procedencia y licencias](#ffmpeg-procedencia-y-licencias). **Si compartes el instalador** debes ofrecer su código fuente correspondiente completo (ver ese apartado). La alternativa sería un FFmpeg LGPL sin x264, x265 ni rubberband, retirando H.265 por CPU y el cambio de tono. |
| **Electron / Chromium** | MIT (Electron) y licencias de Chromium (BSD y otras) | Los avisos van en `LICENSES.chromium.html` junto al ejecutable. |
| **Python 3.12** | PSF | Redistribuible; incluido sin cambios (sin pruebas ni Tk). |
| **Paquetes de Python** (FastAPI, Starlette, NumPy, faster-whisper, CTranslate2, onnxruntime, PyAV…) | MIT, BSD, Apache-2.0, MPL-2.0 (`certifi`, `tqdm`), PSF | Permisivas, salvo la nota de MPL (a nivel de archivo, sin cambios nuestros). Ver el inventario. |
| **PyAV** (`av`, con sus bibliotecas `av.libs`) | BSD-3-Clause; las bibliotecas de FFmpeg que lleva son **LGPL** | Dinámicas y sin modificar. |
| **OpenCV contrib (headless)** (seguimiento de movimiento) | Apache-2.0; su `opencv_videoio_ffmpeg` lleva FFmpeg **LGPL** | Dinámico y sin modificar; la licencia completa va en `cv2\LICENSE-3RD-PARTY.txt`. Pesa 124 MB instalado. No se usa ningún modelo ni algoritmo patentado (CSRT y KCF). |
| **sherpa-onnx** y **sherpa-onnx-core** (diarización) | Apache-2.0 | Motor de inferencia ONNX para la separación de hablantes: 2,2 + 16,9 MB (lleva su propio onnxruntime). |
| **JASSUB** (vista previa de subtítulos en la interfaz, libass compilado a WebAssembly) | LGPL-2.1+ (y las de sus bibliotecas: FreeType, HarfBuzz, FriBidi… ) | Va como archivos aparte dentro de la interfaz, sin modificar. |
| **Bibliotecas CUDA de NVIDIA** (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`, `nvidia-cuda-nvrtc-cu12`) | **Licencia propietaria de NVIDIA** (CUDA Toolkit Supplement y cuDNN Supplement) | **Desde el 2026-11-03 no van en el instalador** (ADR-0017): con una tarjeta NVIDIA se descargan desde la app, de PyPI, con su tamaño y licencia a la vista (ver abajo). Solo las usa la app, para que Whisper use la GPU. |
| **Fuentes** (`assets\fonts`) | SIL OFL 1.1 y Apache-2.0 | Uso y redistribución permitidos conservando el aviso de copyright y los textos de licencia; la lista exacta con SHA-256 está en `assets\fonts\LICENSES.md`, junto con `OFL-1.1.txt` y `LICENSE-Apache-2.0.txt`. |
| **Modelos de IA** | Ver abajo | **No se incluyen en el instalador**: se descargan desde la app, mostrando antes su tamaño y su licencia y pidiendo tu confirmación. |

## Modelos (se descargan con confirmación)

| Modelo | Licencia | Tamaño |
|---|---|---|
| Whisper small (`Systran/faster-whisper-small`) | MIT | 464 MB |
| Whisper large-v3-turbo (`mobiuslabsgmbh/faster-whisper-large-v3-turbo`) | MIT | 1,5 GB |
| Qwen3-8B Q4_K_M (`Qwen/Qwen3-8B-GGUF`) | Apache-2.0 | 4,7 GB |
| Qwen3-4B Q4_K_M (`Qwen/Qwen3-4B-GGUF`) | Apache-2.0 | 2,3 GB |
| llama.cpp b11641 (servidor del modelo de lenguaje, CUDA 12.4) | MIT (llama.cpp) + DLL de CUDA con licencia de NVIDIA | 628 MB |
| llama.cpp b11641 (CPU y Vulkan, `ggml-org/llama.cpp`) | MIT | 31 MB |
| Qwen3-1.7B Q4_K_M (`unsloth/Qwen3-1.7B-GGUF`, cuantización de Unsloth de `Qwen/Qwen3-1.7B`; LICENSE del repositorio de Qwen) | Apache-2.0 | 1,1 GB |
| YuNet 2023-mar (`opencv/opencv_zoo`, detección de caras) | MIT | 0,22 MB |
| DeepFilterNet3 (`deep-filter` 0.5.6 de `Rikorose/DeepFilterNet`, reducción de ruido) | MIT o Apache-2.0, a elección | 25,7 MB |
| Diarización: segmentación pyannote 3.0 (convertida por sherpa-onnx) + CAM++ de 3D-Speaker (`speech_campplus_sv_zh_en_16k-common_advanced`) | MIT + Apache-2.0 | 34 MB (6,6 + 27,0) |
| Silero VAD (detección de voz, dentro de los paquetes de Python) | MIT | incluido |
| Bibliotecas de NVIDIA para la GPU: `nvidia-cublas-cu12` 12.9.2.10, `nvidia-cudnn-cu12` 9.27.0.42, `nvidia-cuda-nvrtc-cu12` 12.9.86 (ruedas oficiales de PyPI) | Propietaria de NVIDIA | 1,37 GB (1 372 639 935 bytes); ~2 GB instaladas |

Lo que escribe cada modelo (subtítulos, textos de gráficos, interpretación de comentarios) es **tuyo**: las licencias de estos modelos no reclaman derechos sobre el resultado.

## FFmpeg: procedencia y licencias

> **No es una conclusión legal.** Recoge lo comprobado en la compilación; el cumplimiento completo (GPL, LGPL, avisos de cada biblioteca y patentes) necesita una revisión especializada antes de distribuir el instalador.

### Qué FFmpeg usa el editor
| Dato | Valor |
|---|---|
| Compilación | Propia, variante `win64-editoria-8.1`, hecha con los scripts de [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds) (commit `63ac3265b0789ea16c7b1f8351cd2ad195a28722`, MIT) adaptados a lo que usa el editor |
| FFmpeg | <https://github.com/FFmpeg/FFmpeg.git>, commit `a35157abb96167fd7308edc92b55408d5bb084b0` (`n8.1.3-34-ga35157abb9`, sobre la etiqueta `n8.1.3`), sin parches propios |
| Versión que informa | `n8.1.3-34-ga35157abb9-20261108`; compilado con gcc 16.2.0 (crosstool-NG 1.29.0.7), MinGW x86_64, enlace **estático** |
| Archivos | `ffmpeg.exe` SHA-256 `4227b382237e62ee5a00d1941d90f847195b6ccee55e043a221e2ca75eb4ef4e`; `ffprobe.exe` `f742b863d976c85cc1aba9c574b58bdb4507c4e15e6cbe994f6fcdc43a4f27e7`; `LICENSE.txt` (GPL v3) `8ceb4b9ee5adedde…`. **Sin `ffplay`** (el editor no lo usa ni el instalador lo lleva) |
| Paquete | `build\ffmpeg-editoria\artefactos\ffmpeg-n8.1.3-34-ga35157abb9-win64-editoria-8.1.zip` (SHA-256 `510e1526…a72c`). Las huellas están fijadas en `scripts\ffmpeg-editoria.json` |
| Instalación y cambio | `scripts\fetch-tools.ps1` instala esta compilación desde el `.zip` y nunca la sustituye (tampoco con `-Force`); `scripts\cambiar-ffmpeg.ps1` cambia entre ella y la anterior |
| Anterior (conservada para volver atrás) | Build `win64-gpl` de BtbN `n8.1.3-18-g46d899d7a0` (`ffmpeg.exe` `b92e8ddc…`), en `tools\ffmpeg-anterior`, con su `ffplay.exe` y su licencia |

**Configuración** (`ffmpeg -buildconf`, resumida): `--enable-gpl --enable-version3 --disable-debug --disable-network --disable-ffplay`; sin entradas ni salidas de dispositivos (salvo `lavfi`); sin Vulkan, OpenCL, VAAPI ni `cuda-llvm`; sin libzvbi, ARIB, libjxl, ni los demultiplexores DASH e IMF. Bibliotecas activadas: libx264, libx265, libvpx, libopus, libmp3lame, libass, libfreetype, libharfbuzz, libfribidi, fontconfig, libxml2, libvidstab, librubberband, libzimg, libdav1d, librsvg, libsnappy, ffnvcodec/NVENC, AMF, libvpl, zlib, lzma e iconv. `--extra-libs=-lgomp --extra-ldflags=-pthread`. La línea completa está en el binario y en `configuracion\config.log` de la fuente.

### Bibliotecas incluidas y su licencia
Repositorio y commit exactos de cada una: ETAPA4 §18.2. La licencia es la registrada al preparar la descarga. **Falta comprobarla una a una contra el `LICENSE` de cada fuente archivada**, salvo vid.stab, que ya se comprobó.

| Licencia | Bibliotecas | Para qué las usa el editor |
|---|---|---|
| **GPL-2.0+** (hacen GPL el binario entero) | x264, x265, rubberband, fftw3 (dependencia de rubberband) | H.264 y H.265 por CPU; cambio de tono |
| **LGPL** | LAME (LGPL-2.0+), FriBidi (LGPL-2.1+), **vid.stab (LGPL-2.1+**: así lo dice su `RELICENSE.md` en el commit usado; hasta la v1.1.2 era GPL-2.0+), glib (LGPL-2.1+), cairo (LGPL-2.1, elegida frente a MPL-1.1), pango (LGPL-2.0+, aviso pendiente), librsvg (LGPL-2.1+), libiconv (LGPL, versión pendiente) | MP3, texto bidireccional, estabilización, SVG |
| **Apache-2.0** (solo en 4 crates de Rust de librsvg) | — | Obligan a la **versión 3** de la GPL (`--enable-version3`) |
| **Permisivas** (BSD, MIT, ISC, Zlib, PNG, 0BSD, WTFPL, «Old MIT», MIT/HPND) | dav1d, libvpx (BSD-3 + `PATENTS`), opus (BSD-3; su modelo, BSD a confirmar), snappy, libass (ISC), harfbuzz, freetype (FTL o GPL-2.0; se elige GPL-2.0), fontconfig, libxml2, zlib, xz, libpng, pixman, libffi, libsamplerate, libunibreak, pcre2, zimg (WTFPL; sus submódulos, a confirmar), mingw-w64 y mingw-std-threads (según la parte), crates de librsvg (MIT, Apache-2.0, MPL-2.0…) | AV1, VP9, Opus, HAP, subtítulos, fuentes, `zscale`, SVG, compresión |
| **Cabeceras de aceleración por hardware** | ffnvcodec (MIT), AMF (MIT + aviso de AMD sobre patentes), libvpl (MIT) | NVENC; AMF y Quick Sync (sin probar en este equipo) |

### Código fuente correspondiente
- **FFmpeg y la compilación:** `build\ffmpeg-editoria\artefactos\ffmpeg-n8.1.3-34-ga35157abb9-win64-editoria-8.1-fuente\` (12 MB). Contiene:
  - la fuente de FFmpeg en el commit exacto (`git archive`);
  - `parches-aplicados.diff` (vacío);
  - `origen.txt`;
  - la configuración (`config.log`, `config.mak`, `config.h`) y el entorno;
  - el script interno, el `Dockerfile` y la imagen de compilación (`sha256:a06ca13f…`);
  - los scripts de compilación adaptados;
  - `SHA256SUMS`.
- **Bibliotecas:** los 37 paquetes de fuente de la descarga 2, verificados por commit (ETAPA4 §18.8). Se conservan en la caché de compilación (627 MB).
- **Respaldo verificable (ETAPA 7):** una copia local del autor (unos 711 MB). Reúne:
  - la fuente de FFmpeg y de la compilación;
  - el `.zip` de binarios;
  - los 39 paquetes de la caché, copiados sin enlaces y con `xz -t` correcto;
  - los manifiestos, `THIRD-PARTY-NOTICES.txt` y `SOURCE.txt`;
  - un `SHA256SUMS` de todo y `VERIFICAR.ps1`, que comprueba las 63 huellas.
- **Avisos y nota de la fuente:** junto a los binarios, en `tools\ffmpeg\`, el instalador lleva:
  - `THIRD-PARTY-NOTICES.txt`: 3,95 MB y 728 textos de licencia de FFmpeg y sus 36 bibliotecas, incluidos los *crates* de Rust de librsvg, más la **GCC Runtime Library Exception v3.1** (sección 38) para `libgcc`, `libstdc++` y `libgomp`. Se extrajeron de las fuentes archivadas con `generar_avisos.py`.
  - `SOURCE.txt`: qué forma la fuente correspondiente y el enlace directo de descarga en GitHub Releases (`https://github.com/bralakfix/Film-More-Cut/releases/tag/v0.19.1`, archivo `ffmpeg-n8.1.3-34-win64-editoria-8.1-fuente-completa.tar`).
- **Evidencias:** manifiestos de los scripts (`manifiesto-btbn-2026-11-07-v4.*`), compilación y pruebas.

### Obligaciones al distribuir el instalador (resumen para la revisión legal)
| Obligación | Origen | Estado |
|---|---|---|
| Acompañar los binarios del texto de la GPL v3 | GPL v3 §4–§6 | ✔ `LICENSE` (`docs\LICENSE.txt`) y `tools\ffmpeg\LICENSE.txt` van en el instalador |
| Ofrecer la fuente correspondiente completa en el mismo sitio y durante el mismo tiempo que el instalador | GPL v3 §6 d | ✔ `SOURCE.txt` enlaza a la misma Release (`v0.19.1`), junto al archivo `ffmpeg-n8.1.3-34-win64-editoria-8.1-fuente-completa.tar` |
| No añadir restricciones sobre `ffmpeg.exe` y `ffprobe.exe`: la EULA y las comprobaciones no pueden prohibir sustituirlos, estudiarlos ni modificarlos | GPL v3 §10 | ✔ El editor no incluye EULA restrictiva y solo comprueba capacidades |
| Reproducir los avisos de copyright y las licencias de las bibliotecas permisivas (BSD, MIT, ISC, Zlib, Apache-2.0 con su NOTICE, MPL-2.0…) | Cada licencia | ✔ `THIRD-PARTY-NOTICES.txt` (generado; revisión manual de 4 bibliotecas pendiente) |
| Textos de la biblioteca de tiempo de ejecución de GCC (`libgcc`, `libstdc++`, `libgomp`), con la GCC Runtime Library Exception | Licencia de GCC | ✔ Incluido en la sección 38 de `tools\ffmpeg\THIRD-PARTY-NOTICES.txt` (v3.1) |
| Licencias de patentes que algunas bibliotecas traen consigo (`PATENTS` de libvpx, aviso de AMD en AMF) | Cada biblioteca | Incluidas en los avisos; **revisión legal pendiente** |
| Posibles licencias de patentes de H.264, H.265 y AAC | Legislación de cada país | **Revisión legal pendiente** (ver abajo) |

### Pendientes de revisión especializada
1. **Confirmar las 4 licencias marcadas como pendientes o «a confirmar»** en `THIRD-PARTY-NOTICES.txt`: pango, libiconv, el modelo de opus y los submódulos de zimg.
2. **Revisión legal de patentes.** H.264/AVC, H.265/HEVC y AAC pueden requerir licencias de patente según el país y el uso, para codificar y para decodificar. Las licencias de x264 y x265 no incluyen patentes, y usar NVENC, AMF o QSV tampoco garantiza cobertura.
3. **Revisión legal de la separación con el editor.** El editor ejecuta FFmpeg como un proceso aparte (agregación, no enlace), y ambos se publican bajo GPL v3.

## Lo que se revisó y cómo

- **Paquetes de Python:** metadatos reales de cada paquete instalado (`License-Expression`, clasificadores, campo `License`); ninguno quedó «sin declarar». No hay licencias GPL ni AGPL entre los paquetes de Python (la GPL está solo en el ejecutable de FFmpeg, que va aparte). Las bibliotecas propietarias de NVIDIA no se incluyen en el instalador.
- **Interfaz:** dependencias directas `React 18` y `react-dom` (MIT), `lucide-react` (ISC) y `JASSUB` (LGPL-2.1+ y compañía), más sus dependencias transitivas empaquetadas en `app/ui/dist/` (`rvfc-polyfill` GPL-3.0, `abslink` Apache-2.0 y paquetes MIT), todas listadas en [licencias-inventario.md](licencias-inventario.md). Todo lo demás de la interfaz es código propio bajo GPL v3.
- **Recursos:** desde el 2026-11-30, las 14 fuentes de `assets/fonts` son copias oficiales de Google Fonts o del proyecto de cada familia (OFL-1.1 o Apache-2.0), con su origen y SHA-256 en `assets/fonts/LICENSES.md` y los textos completos en `assets/fonts/OFL-1.1.txt` y `assets/fonts/LICENSE-Apache-2.0.txt`. Ningún recurso de terceros con licencia restringida se usa.
- **Herramientas de construcción** (no van en el instalador): electron-builder (MIT), NSIS (zlib/libpng), 7-Zip (LGPL + restricción de unRAR, usado solo para empaquetar).

## Si compartes el instalador

1. Incluye `LICENSE.txt`, `LICENCIAS.md`, `licencias-inventario.md`, `assets/fonts/OFL-1.1.txt`, `assets/fonts/LICENSE-Apache-2.0.txt` y los avisos de Electron (ya van instalados).
2. Para FFmpeg GPL: adjunta `ffmpeg-n8.1.3-34-win64-editoria-8.1-fuente-completa.tar` en la misma Release de GitHub (GPL v3 §6 d) junto con `tools\ffmpeg\LICENSE.txt`, `THIRD-PARTY-NOTICES.txt` y `SOURCE.txt` (ya van instalados).
3. El instalador ya no lleva las bibliotecas de NVIDIA: cada usuario las descarga de PyPI desde la app, aceptando su licencia.
4. El instalador no está firmado digitalmente (la firma exige un certificado de pago): Windows SmartScreen avisará de «editor desconocido». Ver [INSTALACION.md](INSTALACION.md).
