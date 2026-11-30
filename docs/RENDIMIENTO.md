# Rendimiento medido

Mediciones reales en este equipo (Ryzen 5 2600, GTX 1080, 16 GB, FFmpeg n8.1.3). Se repiten con:

```bash
.\.venv\Scripts\python.exe scripts\bench_export.py
```

## Modelos de huella de voz para reconocer hablantes (2026-11-05)

Petición del usuario: ¿hay modelos locales que reconozcan mejor una voz a partir de unas frases? Se compararon con el actual (CAM++ de 3D-Speaker, el del paquete de separar hablantes) dos candidatos elegidos por el usuario, descargados solo a `temp\voice-models` (no se instalan en la app; SHA-256 comprobado con el `checksum.txt` de sherpa-onnx):

- **WeSpeaker ResNet34-LM** (VoxCeleb, inglés): 26 530 550 B, CC BY 4.0.
- **3D-Speaker ERes2NetV2** (chino): 71 441 526 B, Apache-2.0.

Cómo repetirlo:

```bash
.\.venv\Scripts\python.exe scripts\bench_voices.py <carpeta del proyecto con su análisis de hablantes> <ruta del video>
```

- **Voces sintéticas** (Sabina es-MX, David y Zira en-US, Maria pt-BR; las únicas instaladas): 8 frases por voz, huella con 3 y se reconocen las otras 5 (20 pruebas). Limpias y **mezcladas con el sonido real de la partida del usuario** (juego, música y otras voces) a 10 y 5 dB.
- **Video real de un usuario** (30 min, 3 hablantes): huella con 8 turnos de la 1.ª mitad; se reconocen los turnos de ≥ 2 s de la 2.ª mitad (101 pruebas). **Sesgo:** quién es quién lo dice la separación de hablantes guardada, hecha con CAM++, y no se ha comprobado a oído; favorece a CAM++.
- «Con seguridad» usa el mismo criterio que la app (parecido ≥ 0,60 y 0,10 por encima del siguiente). EER: error igual (falsos «es él» = falsos «no es él»).

| Modelo | ms por tramo de 3 s (CPU, 4 hilos) | Sintéticas a 5 dB: con seguridad / EER | Video real: al más parecido | Video real: con seguridad | Video real: nombres equivocados | Video real: EER |
|---|---|---|---|---|---|---|
| **CAM++ (actual)** | **44,6** | 95 % / 0,000 | **91,1 %** | 53,5 % | **0 %** | **0,208** |
| ResNet34-LM | 72,2 | 60 % / 0,083 | 78,2 % | 31,7 % | 4,0 % | 0,287 |
| ERes2NetV2 | 199,6 | **100 %** / 0,000 | **91,1 %** | **55,4 %** | **0 %** | 0,238 |

Limpias y a 10 dB, los tres reconocen el 100 % al más parecido (ResNet34-LM, solo 80 % con seguridad a 10 dB).

**Qué significan:**
- **No compensa cambiar de modelo.** ResNet34-LM es peor con ruido y en el video real (y llega a poner un nombre equivocado al 4 %). ERes2NetV2 empata con CAM++ en el video real (+1,9 puntos «con seguridad», peor EER) y aguanta algo mejor el ruido sintético, pero es **4,5 veces más lento** (en el video de 2 h 44 min, unos 7,5 min de reconocimiento en vez de ~1,7) y pesa 71 MB más. Con el sesgo a favor de CAM++, no hay pruebas de que ninguno sea mejor en tus videos.
- **Lo que limita es la propia voz en la partida, no el modelo:** en el video real la misma persona se parece 0,63 (mediana) y distintas 0,28 con CAM++; por eso solo la mitad de los turnos se nombra con seguridad, sin equivocarse ninguno.
- Mejoras con más efecto previsible (propuestas, no medidas): guardar la huella con subtítulos elegidos por el usuario (muestras limpias y seguras) y muestras de varias partidas por persona.

## Exportación (2026-10-20)

Clip de 20 s a 30 fps, origen 720p H.264, un solo clip en la línea de tiempo.

| Destino | Codificador | Calidad | Tiempo | fps de codificación | × tiempo real | Tamaño |
|---|---|---|---|---|---|---|
| 1080p | libx264 (CPU) | media | 8,7 s | 68,7 | 2,29× | 13,7 MB |
| 1080p | libx264 (CPU) | alta | 8,7 s | 68,6 | 2,29× | 18,2 MB |
| 1080p | libx265 (CPU) | media | 25,1 s | 23,9 | 0,80× | 11,8 MB |
| 1080p | h264_nvenc (GPU) | alta | 4,5 s | 132,7 | 4,42× | 31,1 MB |
| 1080p | hevc_nvenc (GPU) | alta | 5,5 s | 108,6 | 3,62× | 23,6 MB |
| 2160p | libx264 (CPU) | media | 31,2 s | 19,2 | 0,64× | 33,1 MB |
| 2160p | h264_nvenc (GPU) | media | 13,6 s | 44,3 | 1,48× | 61,4 MB |

**Qué significan:**
- **La GPU es ~2× más rápida, pero los archivos son más grandes** (31 MB frente a 18 MB a 1080p, calidad «alta»). Por eso el perfil por defecto usa x264 en CPU y la GPU es una opción para cuando importa la rapidez. No se fuerza la GPU, como pediste.
- **H.265 por CPU es lento** en este procesador (0,8× tiempo real) y solo compensa si importa el tamaño.
- **4K con CPU está por debajo del tiempo real** (0,64×): un video de 10 min tardaría ~16 min. Con NVENC, ~7 min.
- Los tamaños son de contenido **sintético** (patrón de prueba con mucho detalle): los videos reales pesarán distinto. Sirven para comparar codificadores entre sí, no para predecir el tamaño final.
- Con el origen en 720p, parte del tiempo se va en decodificar y escalar; un origen 4K tardaría más.

## Exportación E5: cada codificador con vídeo real (2026-10-30)

**Qué se midió:** un tramo de 10 s (de 20 a 30 s) de una **grabación de juego real** (`prueba1_60s.mp4`: H.264 1920×1080 a 60 fps, 6 Mb/s, AAC). Destino 1920×1080 a 60 fps, calidad «alta», 3 repeticiones por caso (mediana y rango). El tiempo es el de la exportación completa tal como la hace el editor, **incluida la verificación**, que decodifica el archivo entero. RAM: pico de los procesos de FFmpeg. CPU: tiempo de CPU de FFmpeg ÷ tiempo real (12 hilos = 12 núcleos). GPU: `nvidia-smi` cada 0,5 s. Condiciones: FFmpeg n8.1.3, controlador NVIDIA 582.66; al empezar, la GPU tenía 336 MiB en uso y 6 % de carga (solo el escritorio); el equipo seguía en uso normal (sin juegos ni otras exportaciones).

```bash
.\.venv\Scripts\python.exe scripts\bench_export_e5.py
```

| Codificador | Tiempo (rango) | fps | × tiempo real | Tamaño (10 s) | RAM pico | CPU (núcleos) | VRAM extra | Estimación |
|---|---|---|---|---|---|---|---|---|
| H.264 CPU (libx264) | 14,6 s (14,6–15,9) | 41 | 0,68× | 17,8 MB | 871 MB | 10,2 | — | +1,7 % |
| H.265 CPU (libx265) | 35,0 s (34,8–35,8) | 17 | 0,29× | 14,6 MB | 751 MB | 9,5 | — | +1,1 % |
| H.264 GPU (NVENC) | 4,9 s (4,8–5,1) | 122 | 2,03× | 37,1 MB | 408 MB | 6,2 | +242 MB | +1,7 % |
| H.265 GPU (NVENC) | 5,3 s (5,2–5,5) | 113 | 1,88× | 19,4 MB | 283 MB | 5,6 | +169 MB | +1,4 % |
| VP9 (WebM) | 50,0 s (49,9–50,7) | 12 | 0,20× | 17,2 MB | 508 MB | 7,8 | — | +1,0 % |
| ProRes 422 HQ (MOV) | 28,9 s (28,5–28,9) | 21 | 0,35× | 550,6 MB | 301 MB | 11,0 | — | +0,1 % |
| DNxHR HQ (MOV) | 5,7 s (5,7–6,3) | 105 | 1,74× | 525,2 MB | 1033 MB | 8,5 | — | 0,0 % |
| CineForm (MOV) | 17,5 s (17,4–17,7) | 34 | 0,57× | 624,1 MB | 831 MB | 4,4 | — | 0,0 % |
| GIF 480×270 a 15 fps | 4,9 s (4,7–5,0) | 31 | 2,02× | 14,6 MB | 272 MB | 2,5 | — | +0,6 % |
| MP3 (solo audio) | 0,3 s | — | 29,9× | 0,23 MB | 20 MB | 0,4 | — | −0,6 % (cuenta) |

Estimación con el **minuto entero** (lo que vería el usuario en la ventana):

| Codificador | Estimado (margen) | Tiempo de la estimación | Real | Tiempo de exportar | Error |
|---|---|---|---|---|---|
| H.264 CPU | 101,5 MB (79,2–126,2) | 11,5 s | 98,7 MB | 76,8 s | +2,8 % |
| H.264 GPU (NVENC) | 211,8 MB (162,9–261,7) | 6,1 s | 202,9 MB | 24,7 s | +4,4 % |

**Qué significan:**
- **Con vídeo real a 1080p y 60 fps, H.264 por CPU no llega al tiempo real** (0,68×): 10 minutos de montaje tardarían unos 15 minutos. Por GPU, unos 5 (2,03×). Las cifras de 2026-10-20 eran más rápidas porque el origen era 720p a 30 fps y sintético.
- **A la misma calidad «alta», NVENC H.264 da archivos del doble de tamaño** que x264 (37,1 frente a 17,8 MB). **H.265 por GPU** es casi igual de rápido (1,88×) y pesa lo mismo que x264 (19,4 MB): es el mejor equilibrio medido. **No se ha medido la calidad visual** (VMAF o SSIM): que el tamaño se parezca no prueba que la imagen sea igual.
- **VP9 es el más lento** (0,20×): 10 minutos tardarían unos 50. Solo compensa si hace falta WebM.
- **Intermedios:** pesan unas 30 veces lo que H.264 (≈ 3,3 GB por minuto a 1080p60). **DNxHR es 5 veces más rápido que ProRes** (1,74× frente a 0,35×) con un tamaño parecido. CineForm solo usa 4,4 de los 12 hilos.
- **Memoria:** el máximo fue 1,03 GB (DNxHR); con 16 GB no es un límite a 1080p. La VRAM extra de NVENC es pequeña (170–240 MB).
- **La estimación del tamaño acertó en todos los casos:** a ±2 % en los tramos de 10 s y a +2,8 % y +4,4 % en el minuto entero, siempre dentro del margen que muestra. Cuesta un 15 % (CPU) o un 25 % (GPU) del tiempo de exportar.
- **La carga de la GPU que da `nvidia-smi` (4–7 %) no mide el codificador NVENC**, que es un circuito aparte: no se midió su ocupación (haría falta `utilization.encoder`). Lo fiable de NVENC es el tiempo y la VRAM.
- Es **un solo vídeo** (juego, mucho movimiento): un vídeo hablado con fondo quieto pesaría bastante menos con los mismos ajustes.

**Propuestas (no implementadas):**
1. Ajustar el CQ de NVENC H.264 para que «alta» pese como x264, o recomendar H.265 por GPU como opción rápida, **después de medir la calidad** con VMAF o SSIM.
2. Poner «lento» en la etiqueta de VP9 y avisar de que DNxHR es el intermedio rápido.
3. Medir la ocupación real del codificador NVENC (`utilization.encoder`) y repetir con un vídeo hablado y con 4K.

## Sincronía de audio y video tras cortes

Montaje de `sync.mp4` (destello blanco y pitido de 1 kHz al inicio de cada segundo) con una sección eliminada, exportado y medido sobre el archivo final:

| Destello / pitido esperado | Desfase audio − video medido |
|---|---|
| 0 s | 0,1 ms |
| 1 s | 0,0 ms |
| 2 s (primer instante tras el corte) | 0,0 ms |
| 3 s | 0,0 ms |

El criterio de aceptación es ≤ 1 fotograma (33 ms a 30 fps). Cada destello y cada pitido cae además en el segundo esperado, con una tolerancia de un fotograma.

> Al preparar esta prueba, la primera versión del archivo de prueba mostraba un desfase creciente (hasta 18 ms) que **no era del montaje sino del propio archivo de prueba**: el filtro `volume` con `enable` solo conmuta en fronteras de bloques de 1024 muestras. Se cambió a `aevalsrc`, que evalúa muestra a muestra, y se midió el archivo de origen (0 ms) antes de medir la exportación.

## Exportación por segmentos con caché (2026-10-22)

Medido con `scripts\bench_phase8.py 10`: un montaje de **10 minutos** (60 clips de 10 s de un origen 720p con audio, cada uno desde un punto distinto, para que ningún trozo se repita) exportado a **1080p, libx264, calidad media**. Ryzen 5 2600, FFmpeg n8.1.3. «Antes» es la exportación de una sola pasada; «después», la exportación por segmentos (20 trozos de 30 s).

| Caso | Una pasada (antes) | Por segmentos (después) | Mejora |
|---|---|---|---|
| Primera exportación (caché vacía) | 242,4 s (2,48× tiempo real) | 250,3 s (2,40×) | +3,3 % de coste |
| Volver a exportar **sin cambios** | 242,4 s | **2,4 s** | 101× |
| Volver a exportar tras **cambiar el color de un clip** | 242,6 s | **18,6 s** (1 trozo de 20 recodificado) | 13× |

Tamaño del archivo idéntico en todos los casos (385 MB ± 0,2 MB). El grafo de filtros de una pasada tiene 60 entradas y 32 831 caracteres; el de cada trozo, 3 entradas y 1 311 caracteres.

**Cómo se llegó a esos números** (tres versiones medidas, la misma prueba):

| Versión | Caché vacía | Sin cambios | Un clip cambiado | Qué se descubrió |
|---|---|---|---|---|
| 1. Trozos + audio + verificación de todo el archivo | 270,5 s (+6,5 %) | 34,0 s | 56,6 s | Con la caché vacía y sin cambios, el tiempo fijo (34 s) era la mezcla de audio (15 s) y la verificación que decodifica el archivo final entero (19 s). |
| 2. Cada trozo se decodifica **una vez**, al crearlo; el archivo final solo comprueba su estructura y su audio; el audio también se guarda en la caché | 287,3 s (+15,7 %) | 2,0 s | 21,8 s | El tiempo fijo desaparece, pero con la caché vacía el audio (15 s) ya no corría a la vez que el video, y la decodificación por trozo suma. |
| 3. El audio se mezcla **en paralelo** con la codificación de los trozos (es casi una sola hebra; x264 usa las demás) | **250,3 s (+3,3 %)** | **2,4 s** | **18,6 s** | Versión final. |

- **El coste de partir es ~3 %** la primera vez; se recupera en cuanto se vuelve a exportar una vez.
- **Un trozo repetido se reutiliza dentro de la misma exportación** (la caché es por contenido): en una primera medición con clips repetidos cada 10, la mitad de los trozos salió de la caché de la propia exportación. Esa medición se descartó por no representar un montaje real.
- **Equivalencia con la exportación de una vez** (pruebas con FFmpeg real): misma duración (±0,025 s); diferencia media por fotograma < 4/255 en todos los fotogramas (con subtítulos grabados y con gráficos de Electron también); sincronía A/V en las uniones: 0,0–0,1 ms de desfase entre destellos y pitidos; sonoridad dentro de ±1 LU del objetivo y a menos de 0,5 LU de la exportación de una pasada.
- **Cuándo se parte** («auto»): montaje de más de 90 s con puntos de corte seguros. Un punto es seguro si ningún clip de video o gráfico, ninguna transición ni ningún subtítulo grabado lo cruza. Un montaje sin cortes (un solo clip largo) no se parte.

## Fase 9: seguimiento de movimiento y máscaras (2026-10-22)

Medido con `scripts\bench_phase9.py` (Ryzen 5 2600).

| Seguimiento de 20 s (600 fotogramas, 1280×720 analizado a 320×180) | Tiempo | Fotogramas/s |
|---|---|---|
| CSRT (preciso) | 13,3 s | 45 |
| KCF (rápido) | 2,3 s | 122 (perdió el objeto en el fotograma 279: el contenido de prueba son barras de color) |

Un clip de 10 s tarda ~7 s en seguirse con CSRT. En una prueba con un objeto sintético que se mueve en diagonal (60 fotogramas), el error medio de la posición fue < 2 píxeles y el máximo < 5 en 320×240.

| Imagen de máscara a 1920×1080 | Antes | Después |
|---|---|---|
| Elipse (original) | 154 ms | 149 ms (sin cambios) |
| Rectángulo redondeado | 199 ms | 51 ms |
| Polígono de 8 lados | 1 289 ms | 294 ms |
| Estrella de 5 puntas | 1 526 ms | 396 ms |
| Polígono libre de 32 puntos | 4 611 ms | 131 ms |
| Estrella − círculo + rectángulo | 1 730 ms | 164 ms |

La primera versión calculaba cada forma a 1080p completos (hasta 4,6 s por máscara y por clip en cada exportación). Ahora las formas con muchos bordes se calculan a 1/2–1/4 del tamaño (el trabajo = píxeles × bordes no pasa de 6 millones) y FFmpeg las escala al tamaño del clip: el borde suave queda igual y los bordes duros salen con un ligero antialiasing. La vista previa calcula la misma fórmula en TypeScript a 256 px de lado largo; coincide con la de la exportación a ≤ 1/255 en 9 casos de referencia.

## Fase 9b: caras, ruido por modelo y diarización (2026-10-22)

Medido con `scripts\bench_phase9b.py` (Ryzen 5 2600, sin GPU).

**Caras (YuNet, CPU):** 640×360, 30 muestras (6 s a 5 por segundo): leer los fotogramas 0,18 s; detectar 16 ms por muestra (63 muestras/s). Un clip de 10 minutos son 3 000 muestras: ~1 minuto. Error de posición (cara dibujada con posición conocida): media 0,26 %, máximo 0,38 % del ancho.

**Ruido (DeepFilterNet3 frente al filtro afftdn de la Fase 5)**, voz sintética de 21,2 s con ruido blanco:

| Relación señal/ruido | Filtro | Suelo en silencios | Voz/error | WER (Whisper small) |
|---|---|---|---|---|
| 10 dB | sin filtrar | −32,1 dB | 13,2 dB | 0,00 |
| | afftdn 20 dB | −37,9 dB | 17,0 dB | 0,00 |
| | DeepFilterNet3 | −52,5 dB | 17,9 dB | 0,00 |
| 5 dB | sin filtrar | −27,2 dB | 8,2 dB | 0,02 |
| | afftdn 20 dB | −29,1 dB | 9,7 dB | 0,02 |
| | DeepFilterNet3 | −53,6 dB | 15,1 dB | 0,02 |
| 0 dB | sin filtrar | −22,2 dB | 3,2 dB | 0,07 |
| | afftdn 20 dB | −22,8 dB | 3,7 dB | 0,09 |
| | DeepFilterNet3 | −54,1 dB | 12,5 dB | 0,13 |

Tiempo: 0,15 s por segundo de audio (6,7× el tiempo real; una hora, ~9 minutos), alineado a 0,0 ms. «Voz/error» es la voz limpia frente a lo que difiere de ella tras alinear el retardo (más alto = más fiel). El modelo gana en suelo de ruido y fidelidad; con ruido muy fuerte (0 dB) distorsiona la voz lo bastante para que Whisper falle más, por eso la transcripción usa siempre el audio original. El afftdn de la Fase 5 retrasaba el audio 24,9 ms; ya se compensa.

**Diarización (CPU):** conversación de 21,5 s con 3 voces: 2,6 s (8,2× el tiempo real), 3 hablantes, 6 turnos, 99,5 % de acierto. Dos voces femeninas parecidas: 77,9 % (se funden en una).

**Con un video real (40 min, 1080p60, estéreo 44,1 kHz):** caras 439 s (5,5×), ruido 626 s (3,8×), hablantes 365 s (6,6×), Whisper large-v3-turbo en GPU 203 s (16×).

## Vista previa del montaje

Reproducción verificada en el navegador integrado a través de un corte entre dos clips contiguos del mismo medio: el tiempo del medio sigue al de la línea de tiempo con ≤ 50 ms de diferencia (incluye la cuantización a fotogramas del código de tiempo) antes y después del corte, y siempre hay exactamente un clip visible (sin huecos negros).

## Transcripción (2026-10-21)

Medido con `scripts\bench_asr.py 600`: 10,1 minutos (606 s) de voz sintética es-MX («Sabina») con texto conocido, perfil `es-MX`, VAD activo. Ryzen 5 2600 + GTX 1080. Cada caso carga el modelo en un subproceso nuevo (el tiempo de carga es el de arranque en frío con el modelo ya en disco).

| Modelo | Dispositivo | Cálculo | Carga | Transcripción | × tiempo real | VRAM extra | WER |
|---|---|---|---|---|---|---|---|
| Whisper small | GPU | int8_float32 | 2,9 s | 46,7 s | 13,0× | 541 MB | 0,001 |
| Whisper large-v3-turbo | GPU | int8_float32 | 7,5 s | 37,2 s | 16,3× | 1190 MB | 0,000 |
| Whisper small | CPU | int8 | 1,4 s | 207,3 s | 2,9× | — | 0,000 |
| Whisper large-v3-turbo | CPU | int8 | 3,3 s | 705,9 s | 0,86× | — | 0,000 |

- En la GPU, large-v3-turbo es **más rápido y más preciso** que small a cambio de ~650 MB más de VRAM; sobra margen en los 8 GB. Es el modelo recomendado si está instalado; small es el respaldo ligero.
- En CPU solo small es práctico (≈ 3× tiempo real); turbo en CPU tarda más que la duración del audio (0,86×), y la app lo permite pero conviene usar la GPU.
- `float16` no está disponible en Pascal: se usa `int8_float32`. La VRAM vuelve al nivel previo al terminar el subproceso.
- **Precisión:** el WER ≈ 0 es con **voz sintética limpia**, que es el caso fácil para Whisper. También dio WER 0,0 con ruido blanco a 10 dB y no generó texto con silencio ni ruido solo. No es una medida de la precisión con voz humana real (acentos, reverberación, varias voces, música de fondo): eso falta por medir con grabaciones reales.
- **Sincronía:** tras cortar una frase del montaje y exportar con subtítulos, al volver a transcribir el audio exportado el 100 % de las palabras coincidió con las de los subtítulos proyectados, con desfase mediano de 7 ms y máximo de 107 ms.
- Con 20 s de audio el arranque en frío domina (3–8 s); con audios largos la carga es despreciable.

## Edición asistida por IA (2026-10-21)

Medido con `scripts\bench_ai.py 24` por la API real del backend: **9,9 minutos** (595 s) de habla sintética es-MX en 24 bloques, cada uno con muletillas («este», «o sea»), una repetición, un falso arranque y pausas de duración conocida (96 fragmentos que deben quitarse, 301 s de voz que debe conservarse). Whisper large-v3-turbo en GPU, Qwen3-8B Q4_K_M (todas las capas en la GTX 1080), versión de revisión en 540p con libx264.

| Paso | Tiempo | Detalle |
|---|---|---|
| Transcripción literal (turbo, GPU) | 39,5 s | 18,5× tiempo real |
| Silencio del audio (FFmpeg `silencedetect`) | 0,2 s | |
| Detectores + plan | < 1 s | 168 cambios |
| Modelo de lenguaje (52 casos dudosos + resumen y títulos) | 107 s | 12 llamadas, 7.774 tokens de entrada, 2.445 de salida, **24,5 tokens/s**; arranque en caliente 6,6 s (en frío, con el modelo aún no en la caché del disco, ~37 s) |
| **Análisis completo** | **147 s** | 0,25× la duración del medio |
| Aplicar el plan (168 cambios, una operación) | 0,17 s | el montaje pasa de 595,4 s a 369,6 s |
| Renderizar la versión de revisión (540p) | 96 s | |
| Transcribir el resultado para comprobarlo | 63 s | |

Calidad frente a la verdad conocida del audio:

| Medida | Resultado |
|---|---|
| Fragmentos que sobraban y se propone quitar (≥ 70 % cubiertos, categoría correcta) | **95 de 96** |
| Voz que debía conservarse y se propuso quitar | **0,11 s de 301 s** (redondeo a fotograma en los bordes) |
| Repeticiones detectadas | 24 de 24 (sin falsos positivos) |
| WER del montaje resultante frente al texto esperado | **0,0025** (1 palabra) |
| Pausas | 73 acortadas dentro de silencios reales; ninguna se elimina entera |

- **El fragmento que falta no es un fallo de detección, es una protección.** En una pasada de 10 minutos Whisper entró en un **bucle de alucinación** («que es lo que es lo…», palabras de 30 ms) sobre voz real. La primera versión del análisis lo tomó por 35 repeticiones y propuso microcortes dentro de voz real (la medida «voz perdida» subió a 1,24 s). Ahora las transcripciones degeneradas (palabras de milisegundos seguidas, o la misma secuencia 4 veces seguidas) se ignoran, se avisa en el plan con el tramo afectado y el fragmento vecino queda sin analizar. Resultado: 0,11 s perdidos y una advertencia visible.
- La VRAM vuelve a su nivel anterior en cuanto se detiene `llama-server` (comprobado con `nvidia-smi`): Whisper y el modelo de lenguaje no coinciden en la GPU.
- El modelo de lenguaje es lo más lento del análisis (73 % del tiempo): sin él (casilla desactivable) el análisis de 10 minutos tarda ~40 s.
- Qwen3-8B Q4_K_M ocupa 6,3 GB de VRAM con 8.192 de contexto; con menos VRAM libre se reparten capas entre GPU y CPU, y sin GPU funciona en CPU (más lento).
- **Límite de la medición:** habla sintética con defectos insertados a propósito. No mide la tasa de acierto con habla humana real, donde las vacilaciones son más variadas y los silencios menos limpios.

## Audio, velocidad y color (2026-10-22)

Medido con `scripts\bench_phase5.py` (resultados en `temp\bench_phase5.json`) sobre el mismo medio de 9,9 minutos de la sección anterior (exportación 640×360, libx264) y sobre un video de parches de color 1080p de 20 s.

| Medida | Resultado |
|---|---|
| Exportación base de 9,9 min | 29,3 s |
| Con normalización de sonoridad a −14 LUFS (dos pasadas + verificación) | 70,0 s (**+40,8 s**) |
| Sonoridad: entrada → conseguida | −20,4 → **−13,6 LUFS** (dentro de ±1 LU del objetivo), pico real −0,4 dBTP |
| Ducking: VAD (Silero) sobre 9,9 min | 2,2 s; 137 tramos de voz → 193 keyframes |
| Ducking: reducción de la música bajo la voz (120 ventanas medidas) | **13,9 dB** mín. y media (objetivo ≥ 12 dB) |
| Exportación con la envolvente de volumen | 29,6 s (sin coste apreciable) |
| Cadena de audio (ruido + zumbido + EQ + compresor) sobre 10 min de audio | +2,7 s (≈ 212× tiempo real) |
| Suelo de ruido antes → después de la cadena | −46,1 → **−62,1 dB** (−16 dB) |
| Velocidad 2× (595 → 297,7 s) | exportación 20,9 s |
| Color 1080p, 20 s: sin color / con LUT / opacidad con keyframes | 5,7 s / **13,1 s (+129 %)** / 9,1 s (+60 %) |

Exactitud (pruebas automáticas, con archivos exportados de verdad):
- **Sonoridad:** ±1 LU en 3 objetivos (−14, −16, −23) medido con `ebur128` sobre el archivo final.
- **Zumbido:** ≥ 30 dB de atenuación en la frecuencia de red (50 y 60 Hz) medida por banda.
- **Velocidad 0,5×, 1,5× y 2×:** audio y video sincronizados dentro de 1 fotograma (+10 ms) en un pitido cada 2 s; el tono se conserva con `rubberband`.
- **Color, exportación frente a la tabla numérica:** ΔE76 medio < 1,5. **Navegador (WebGL2) frente a archivo exportado:** ΔE76 medio 1,02, máximo 2,34.

Límites de estas mediciones:
- La LUT 3D se aplica a toda la imagen y encarece la exportación 1080p en +129 % (de 0,28 a 0,66× el tiempo real); no se probó 4K.
- La normalización añade ~41 s por cada 10 min porque mide el audio antes y después.
- El ruido es blanco y estacionario y la voz es sintética: con ruido ambiental real (viento, tráfico, voces lejanas) la reducción será menor.

## Gráficos, efectos y transiciones (2026-10-22)

Medido con `scripts\bench_phase6.py` (resultados en `temp\bench_phase6.json`): un video de 10 s en 1080p a 30 fps (testsrc2, H.264) exportado con libx264 en calidad baja. **Base sin efectos: 4,6 s.** Las diferencias de ±3 % son ruido de medición.

| Qué se añade al clip | Exportación | Sobrecoste |
|---|---|---|
| Blanco y negro (`hue`) · pixelado · máscara de elipse | 4,5–4,6 s | ≈ 0 % |
| Enfoque (`unsharp`) | 5,2 s | +13 % |
| Sepia (pasa por RGB y vuelve) | 5,4 s | +18 % |
| Zoom fijo 2× | 6,0 s | +31 % |
| Desenfoque gaussiano (σ = 6) | 6,9 s | +49 % |
| 3 efectos (blanco y negro + desenfoque + enfoque) | 7,4 s | +59 % |
| **Zoom animado (Ken Burns)** | 8,0 s | **+74 %** |
| **Pantalla verde (`chromakey`)** | 9,1 s | **+97 %** |

- **Transiciones** (dos clips de 5 s, transición de 1 s, 1080p): corte directo 5,9 s; fundido cruzado 5,4 s, cortinilla 5,5 s, deslizar 5,6 s, fundido a negro 5,8 s. No hay sobrecoste medible (la transición solo procesa ~1 s de imagen extra). Una transición propia con `xfade=custom:expr=…` cuesta ~0,5 s por fotograma a 1080p (7,4 s para 15 fotogramas).
- **Gráficos con Electron (1080p):** 150 fotogramas animados en **3,1 s (48 f/s)**; desde la caché, 0,01 s; un solo fotograma (arranque de Electron incluido), 0,6 s. Una escena que no cambia en el clip se dibuja una sola vez. Exportar 10 s con un rótulo animado de 5 s: 8,1 s (**+3,5 s** sobre la base).
- **Vista previa (WebGL, GTX 1080, 1080p, incluida la subida de la imagen):** blanco y negro 1,3 ms, sepia 1,2 ms, desenfoque 3,5 ms, enfoque 0,7 ms, pixelado 0,8 ms, pantalla verde 0,5 ms, cortinilla 0,6 ms por fotograma.
- **Propuestas de gráficos con IA** (6 propuestas sobre un guion de 45 s, Qwen3-8B Q4_K_M en la GPU): 23 s en total incluida la carga del modelo; los detectores solos tardan milisegundos.
- **Plugin con código:** arranque + ejecución de un plugin trivial en su subproceso aislado: 0,10 s (mediana de 8, con Job Object).

### Vista previa frente a exportación (medido)

| Qué | Resultado |
|---|---|
| Gráficos: `<canvas>` del documento frente al lienzo offscreen de la exportación (10 fotogramas, mismo Electron) | **0 píxeles distintos** (prueba automática) |
| Gráficos: el mismo fotograma dibujado en el navegador del editor (lienzo con GPU) frente al PNG exportado por Electron (5 instantes, 640×360) | 96,9–97,4 % de los píxeles **idénticos**; diferencia media 0,10–0,17 sobre 255 en los píxeles cubiertos; los que difieren son bordes con suavizado distinto (GPU frente a CPU) |
| Un fotograma exportado depende solo de su instante | mismo hash suelto o dentro de una secuencia; dos exportaciones, mismos hashes |
| Efectos «exactos» (error medio sobre 255, imagen de prueba 640×360 que pasa por YUV BT.709) | blanco y negro 0,33 · saturación 1,08 · sepia 0,95 · espejos 1,86 · negativo 2,27 |
| Efectos «aproximados» | desenfoque 6,8 · enfoque 2,6 · pixelado 1,39 · pantalla verde 1,78 |
| Transiciones | cortinillas y deslizamientos 1,1–1,6 · fundido cruzado 1,41 · fundido a negro 0,83 · a blanco 1,0 |
| Máscaras (diferencia de alfa) | media 0,005 sobre 255, máximo 1 |
| Zoom: ventana del `<video>` en la página frente a la de `crop` (zoom 2× con foco en (0,25; 0,75)) | misma esquina y mismo tamaño (desplazamiento −100 % vertical, ×2) |

La diferencia en los efectos «exactos» y en las transiciones viene casi toda de los bordes duros de la imagen de prueba (la exportación pasa por YUV 4:2:0 y el shader trabaja en RGB). Los fundidos a negro y a blanco no son lineales en FFmpeg: sus curvas se midieron y el shader las interpola (la primera versión, con una fórmula supuesta, daba 3,0 y 10,1).

Límites de estas mediciones: imágenes sintéticas (no material real); no se midió a 4K; la comparación de gráficos en el navegador se hizo en este equipo (GPU NVIDIA), otro equipo puede rasterizar los bordes de otra forma.

## Fase 16: validación de proyectos largos, caché y presupuesto de VRAM (2026-11-01)

Medido con `pytest tests/python/test_phase16_optimization.py` y `tests/python/test_phase14_creative.py`:

| Prueba / Operación | Resultado medido | Presupuesto / Objetivo |
|---|---|---|
| Montaje de **300 clips** (15 min): dividir clip central, actualizar parámetro, guardar versión y calcular plan de segmentos (`should_segment`) | **< 0,25 s** (15+ segmentos generados) | < 5,0 s |
| Memoria RSS del proceso backend tras construir y operar el montaje de 300 clips | **~180–260 MB** | < 2 048 MB (equipo de 16 GB RAM) |
| Margen de seguridad de VRAM (`system.VRAM_MARGIN_MB`) para SO y visor WebGL2 | **768 MB** reservados | Evita agotamiento de VRAM al alternar modelos IA |
| Exportación real FFmpeg de pantalla dividida (`2h`, 2 pistas de vídeo con recorte y traslación) | **< 1,2 s** (clip de prueba) | Píxeles izquierdo/derecho verificados |
| Exportación real FFmpeg con efecto `vignette`, transición `circleopen` y curva `bezier` | **< 1,5 s** (3 clips de prueba) | Atenuación radial y expresión quíntica verificadas |

## Clips compuestos: coste de exportar con secuencias anidadas (2026-11-03)

**Comando:** `.\.venv\Scripts\python.exe scripts\bench_nested.py 3`, después de cargar `. .\scripts\env.ps1`.

**Condiciones:**
- **Montaje:** 20 s de `long_720p.mp4` (fixture sintético 720p con audio) y encima `frame.png` a media escala.
- **Salida:** 1080p H.264 (libx264, calidad media, por CPU) sin segmentos.
- **Equipo:** FFmpeg n8.1.3, controlador NVIDIA 582.66 con la GPU libre (6 %, 608 MiB). La GPU no interviene.
- Mediana de 3 repeticiones; entre paréntesis, el rango.

| Exportación | Tiempo |
|---|---|
| Sin compuesto (los dos clips sueltos) | **11,08 s** (10,84–11,35) |
| Con los dos dentro de un compuesto, caché vacía (intermedio + exportación) | **18,58 s** (18,20–18,95) |
| El mismo compuesto con el intermedio en la caché | **8,34 s** (8,10–8,40) |
| Solo el intermedio FFV1 sin pérdida con alfa, 20 s de 1080p | 10,52 s · **83 MB** |
| Diferencia de imagen media (0–255) entre la exportación sin compuesto y con él | **0,000** |

**Qué significan:**
- La primera exportación con un compuesto cuesta un **68 %** más en este montaje: es un render completo más.
- Las siguientes, mientras la secuencia no cambie, son un **25 % más rápidas** que sin compuesto: el intermedio ya trae el escalado y la composición, y decodificar FFV1 es barato.
- **El tamaño del intermedio depende mucho del material.** Este fixture es sintético y se comprime muy bien (≈ 33 Mb/s). Con vídeo de cámara real, el FFV1 sin pérdida puede ser **varias veces mayor**: la comprobación de espacio supone hasta 400 Mb/s a 1080p.
- **No medido:** 4K, material de cámara real y varios niveles de anidado.

## Pendiente de medir

- Transcripción y edición asistida con voz humana real y con varios hablantes (las Fases 3 y 4 se midieron solo con voz sintética).
- Análisis con el modelo de 4B y en CPU (solo se midió el de 8B en GPU).
- Exportación con subtítulos grabados en 4K y con muchos subtítulos.
- Exportación con muchos clips y varias capas (el grafo de FFmpeg crece con el número de clips; el render por segmentos de la Fase 8 es la mitigación prevista).
- Memoria durante exportaciones 4K.

## Proyectos largos: 2 horas y 500 clips (Fase 16, 2026-11-02)

Medido en este equipo (Ryzen 5 2600, GTX 1080 8 GB, 16 GB RAM, FFmpeg n8.1.3) sobre un proyecto SQLite `.vedit` de **2 horas exactas (7 200 s)** con **500 clips** de 14,4 s (432 fotogramas a 30 fps, 640×360 H.264 + AAC), ajustes de color cada 10 clips, efectos `vignette` cada 25 clips, curvas de automatización de opacidad cada 40 clips y 12 marcadores. Se repite con:

```powershell
. .\scripts\env.ps1
.\.venv\Scripts\python.exe scripts\bench_phase16.py 3
```

Resumen del proyecto generado:
- **Generación inicial del documento (500 clips + validación):** 214,3 ms
- **Tamaño del archivo `.vedit` en disco:** 172,0 KB
- **Grafo de filtros de una sola pasada (2 h, 500 clips):** 298 200 caracteres y 500 entradas `-i`
- **Plan por segmentos (2 h, 500 clips):** 250 segmentos independientes de ~28,8 s (2 clips por segmento)
- **RAM RSS del proceso Python:** inicio 37,1 MB → fin 93,4 MB (**Δ +56,3 MB**)
- **VRAM GPU NVIDIA (GTX 1080):** 583 MB en reposo → 583 MB al terminar (**Δ +0 MB** con `libx264` en CPU)

| Operación sobre proyecto de 2 h (500 clips) | Mediana (rango de 3 rep.) | Detalle |
|---|---|---|
| Abrir proyecto (`Project.open`) | **139,2 ms** (138,7–139,9) | `PRAGMA integrity_check` + copia de apertura + validación JSON Schema |
| Editar parámetro de clip central (`clip.update` + `Project.apply`) | **177,2 ms** (167,2–178,5) | `apply_edit` 15,5 ms (15,4–20,7), JSON Schema 126,6 ms (126,3–126,6), semántica 11,8 ms (11,8–11,9), resto SQLite |
| Dividir clip central (`clip.split` 500 → 501 clips + `Project.apply`) | **166,7 ms** (165,1–172,7) | Reindexado de pista + parche JSON + validación + transacción SQLite |
| Deshacer (`Project.undo`) | **160,4 ms** (149,2–174,3) | Aplicación de parche inverso + validación JSON Schema + `COMMIT` |
| Rehacer (`Project.redo`) | **153,9 ms** (150,8–165,9) | Reaplicación de parche + validación JSON Schema + `COMMIT` |
| Autoguardado (`Project.backup`) | **8,8 ms** (7,7–10,5) | Copia atómica con `sqlite3.Connection.backup` (172 KB, rotación de 12 copias) |
| Planificar exportación de 1 pasada (`build_plan`, 2 h) | **5 487,8 ms** (5 188,1–5 850,4) | 500 entradas `-i`, grafo monolítico de 298 200 caracteres |
| Planificar exportación por segmentos (`plan_segments`, 2 h) | **39,6 ms** (39,2–40,0) | 250 segmentos independientes (**138× más rápido** que `build_plan` de 1 pasada) |
| Exportar tramo de 6 segmentos (172,8 s, 12 clips) — caché vacía | **17,40 s** (16,94–18,23) | 6 de 6 codificados + mezcla de audio (extrapolado a 250 segmentos / 2 h: ~12,1 min en 640×360) |
| Exportar mismo tramo — caché caliente (sin cambios) | **0,71 s** (0,69–0,75) | 6 de 6 reutilizados de `ContentCache` (**24,5× más rápido**) |
| Exportar mismo tramo — tras cambiar el color de 1 clip | **3,64 s** (3,63–4,00) | Solo 1 de 6 segmentos recodificado y 5 reutilizados de caché (**4,8× más rápido**) |

**Qué significan estos números:**
- **El autoguardado SQLite es instantáneo (8,8 ms):** respaldar un proyecto de 500 clips no bloquea el hilo principal ni el disco porque la instantánea de estado y la cola de operaciones ocupan solo 172 KB.
- **El 71 % del tiempo de cada edición (126,6 ms de 177,2 ms) se va en `validate("project", doc)` (JSON Schema sobre todo el documento):** mutar el clip en Python (`apply_edit`) tarda 15,5 ms y `validate_semantics` tarda 11,8 ms. Con 500 clips la latencia total (~160–177 ms) sigue siendo interactiva, pero al escalar a 2 000+ clips la revalidación completa del esquema en cada edición o `undo`/`redo` crecerá linealmente hasta superar los 500 ms.
- **La planificación por segmentos (`plan_segments`, 39,6 ms) escala mucho mejor que el plan de una sola pasada (`build_plan`, 5,49 s):** construir un único grafo de filtros para 500 clips tarda 138 veces más y genera una cadena de 298 KB con 500 descriptores de entrada `-i`, que en Windows corre el riesgo de chocar con límites de descriptores o de memoria de filtros en FFmpeg. Por segmentos, cada invocación de FFmpeg procesa solo 2 clips (~28,8 s).
- **La caché de segmentos evita reexportar las 2 horas tras un retoque:** cambiar un parámetro de color en un clip obliga a recodificar únicamente el segmento de 28,8 s afectado (~2,9 s de codificación frente a ~12 min del proyecto entero).

**Propuestas (no implementadas):**
1. **Validación incremental de JSON Schema en `Project.apply`, `undo` y `redo`:** validar únicamente las subrutas tocadas por el parche RFC 6902 (p. ej. el objeto `clip` modificado o la pista afectada contra `#/$defs/clip` / `#/$defs/track`) en lugar de revalidar los 500 clips del documento completo en cada operación interactiva; esto reduciría la latencia de edición y deshacer de ~170 ms a ~30–40 ms.
2. **Forzar exportación por segmentos cuando el montaje supere un umbral de clips (p. ej. > 100 clips) sin invocar `build_plan` global:** evitar que la ruta de exportación o de estimación intente construir un grafo monolítico de cientos de miles de caracteres antes de decidir segmentar.
3. **Índice en memoria `clip_id → (track_idx, clip_idx)` o búsqueda binaria por `timeline_start`:** aunque con 500 clips `apply_edit` tarda 15,5 ms, las operaciones que recorren linealmente la pista en cada paso pueden mantener un índice ligero por pista para proyectos de miles de cortes.

## Línea de tiempo con 1000 clips: antes y después de C9 (A9 P1–P4, 2026-11-04)

Medido en el navegador de la app (Chromium, React en **modo desarrollo**, Ryzen 5 2600 sin limitar hilos) con un proyecto de prueba creado en una carpeta de datos aparte: `long_720p.mp4` añadido 500 veces (clips de 14,4 s, 2 h) y su audio separado. Arrastre: 60 pasos de 2 px (dos `pointermove` por fotograma) sobre un clip de vídeo, tiempo entre `requestAnimationFrame`. Zoom: 6 eventos de rueda con Ctrl, hasta dos fotogramas después. Tres repeticiones; el «antes» es el mismo código con los cambios apartados con `git stash`.

| Qué (2 h, 500 clips de vídeo + 500 de audio, panel de 401 px) | Antes | Después |
|---|---|---|
| Tiempo por fotograma al arrastrar un clip (mediana; máximo) | **310–320 ms**; 410 ms | **10 ms**; 24 ms (el ritmo de la pantalla, 100 Hz) |
| Cambio de zoom con Ctrl + rueda (mediana) | **1,12–1,15 s** | **30 ms** |
| Marcas de la regla en la página | 14 422 | 87 |
| Clips en la página | 1000 | 6–8 (los de la vista y un margen) |

**Qué lo explicaba** (medido con `React.Profiler` y la API Long Animation Frames, instrumento temporal ya quitado): el 98 % del fotograma era JavaScript (React), no estilo ni pintado. Con los manejadores estables (P1) los 1000 clips pasaron a costar 1,8 ms por render, pero la **regla** seguía costando **86 ms**: volvía a montar miles de marcas en cada movimiento. El zoom redibujaba los 1000 clips y sus 500 formas de onda.

**Límites:** React de desarrollo es más lento que el de la app empaquetada; no se midió en un equipo básico real.

### Vista previa con corrección de color (C9, A9 P5, 2026-11-04)

Un clip 1280×720 a 30 fps con color, reproduciendo 5 s en el visor (ventana emulada de 1400×900). Se contaron las subidas de fotograma a WebGL (`texImage2D` con un video o un lienzo como origen) envolviendo esa función en la página.

| | Antes | Después |
|---|---|---|
| Subidas por segundo | 63,1 (una por tick del reloj de 62,5 Hz) | **29,1** (una por fotograma real: 143 en 5 s) |
| Datos subidos a la GPU | 232,6 MB/s | **107,3 MB/s** |
| Dibujos WebGL en 5 s | 316 | 146 |

Comprobado a la vista: el lienzo con color es lo que se ve; al buscar en pausa cambia el fotograma; al cambiar el color en pausa (saturación −100) pasa a gris al momento; al reproducir, la imagen avanza con el color aplicado. En una gráfica integrada no se ha podido medir.


## IA de texto por CPU: Qwen3 1.7B con llama.cpp CPU/Vulkan (C8, 2026-11-04)

Motor `llama-cpp-b11641-vulkan`, todo en la CPU (`-ngl 0`, `CUDA_VISIBLE_DEVICES=-1`), contexto 8192. Tres tareas de la app seguidas: interpretar un comentario, revisar la ortografía de una frase y traducir otra (852 tokens de entrada y ~245 de salida). Una ejecución por caso. Se repite con `.\.venv\Scripts\python.exe temp\c8_real.py <hilos>` (script local, no versionado).

| Hilos | Carga | Tokens/s | Comentario | Ortografía | Traducción | RAM pico del servidor |
|---|---|---|---|---|---|---|
| 12 (todos) | 3,6 s | 10,1 | 17,7 s | 2,9 s | 3,0 s | 2253 MB |
| 4 (afinidad) | 2,6 s | 9,5 | 19,6 s | 3,5 s | 2,9 s | 2220 MB |

**Qué significan:** el 1.7B cabe sin problema en un equipo de 8 GB y va casi igual con 4 hilos que con 12 (la generación está limitada por la memoria, no por los núcleos). Un comentario tarda unos 20 s por CPU. La calidad es menor que la del 8B: en ortografía no detectó faltas claras (ver los límites de C8 en `ESTADO_MODULOS.md`).


## Equipo básico simulado: 4 hilos y sin GPU dedicada (ADR-0017, 2026-11-03)

**Advertencia:** estas mediciones son una **simulación en el equipo de desarrollo** (AMD Ryzen 5 2600 de 6 núcleos / 12 hilos, 16 GB de RAM, SSD NVMe) restringiendo el proceso y todos sus hijos a **4 hilos lógicos** (`psutil.Process().cpu_affinity([0, 1, 2, 3])`, equivalentes a 2 núcleos físicos con SMT en Zen+), ocultando la GPU dedicada (`CUDA_VISIBLE_DEVICES=-1`) y codificando exclusivamente por CPU (`libx264`, sin NVENC). Un portátil básico real con CPU de bajo consumo (15 W, p. ej. Intel Core i3-8130U o Ryzen 3 3200U), 8 GB de RAM en un solo canal y SSD SATA más lento tendrá menor ancho de banda de memoria y menor frecuencia sostenida bajo carga térmica que esta simulación.

Se repite con (3 repeticiones por defecto, ventana de 60 s sobre `speech_600s.wav` para la transcripción):

```powershell
. .\scripts\env.ps1
.\.venv\Scripts\python.exe scripts\bench_basic_pc.py 3 60
```

| Operación (equipo básico simulado: 4 hilos CPU, sin GPU) | Mediana (rango de 3 rep.) | Detalle / RAM pico |
|---|---|---|
| Abrir proyecto de 500 clips (2 h, `Project.open`) | **151,5 ms** (147,8–163,2) | `PRAGMA integrity_check` + copia + validación JSON Schema |
| Editar clip central en proyecto de 500 clips (`clip.update`) | **194,1 ms** (175,3–194,6) | Parche JSON + validación + SQLite (en 1 hilo; casi igual que con 12 hilos) |
| Crear proxy **540p** de origen 1080p 20 s (`libx264`, actual) | **4,31 s** (4,30–4,77) | **4,64×** tiempo real · **2,31 MB** (`preset=veryfast`, `crf=25`, `-g 15`) |
| Crear proxy **360p** de origen 1080p 20 s (`libx264`, propuesta ADR-0017) | **3,85 s** (3,85–4,11) | **5,19×** tiempo real · **1,27 MB** (−11 % de tiempo y **−45 % de tamaño y píxeles**) |
| Transcribir con `whisper-small` (CPU 4 hilos, `int8`) | **404,2 s / 6,7 min** (393,6–409,6) para 10 min | Carga **1,45 s** (1,44–1,55), **1,49×** tiempo real (40,35 s en 60 s), RAM pico **666 MB** (660–694) |
| Transcribir con `whisper-large-v3-turbo` (CPU 4 hilos, `int8`) | **1 309,1 s / 21,8 min** (1 309,0–1 338,0) para 10 min | Carga **4,68 s** (4,63–4,72), **0,46×** tiempo real (131,22 s en 60 s), RAM pico **1 871 MB** (1 870–1 885) |
| Exportar clip de 20 s a **720p** (`libx264`, calidad media, 4 hilos) | **10,65 s** (10,57–10,66) | **56,3 fps** (**1,88×** tiempo real), RAM pico árbol **338 MB** (337–338) |
| Exportar clip de 20 s a **1080p** (`libx264`, calidad media, 4 hilos) | **22,17 s** (22,14–22,18) | **27,1 fps** (**0,90×** tiempo real), RAM pico árbol **598 MB** (598–599) |
| RAM RSS del proceso servicio Python (tras 500 clips + pruebas) | **52,3 MB** | Proceso principal del motor/backend (sin modelos IA cargados en su propio espacio) |
| RAM RSS pico del árbol de procesos de **Electron** (15 fotogramas 720p) | **349 MB** (346–353) | Renderizado offscreen en **1,57 s** (0,99–1,97) (proceso principal + GPU + renderer) |

**Qué significan estos números:**
- **En CPU de 4 hilos, `whisper-small` (`int8`) es 3,2× más rápido y consume casi 3× menos RAM que `whisper-large-v3-turbo`:** transcribir 10 minutos de voz con `whisper-small` tarda **6,7 min** (1,49× tiempo real) y usa **666 MB** de RAM pico en el subproceso trabajador (`ai_worker`), mientras que `whisper-large-v3-turbo` cae por debajo del tiempo real (**0,46×**, **21,8 min** para 10 min de audio) y sube a **1 871 MB** de RAM RSS. En un equipo de 8 GB de RAM (donde Windows + navegador/Electron ya ocupan 3,5–4,5 GB), ahorrar **1,2 GB de RAM** durante la transcripción evita entrar en paginación a disco.
- **Exportar a 720p con 4 hilos es el doble de rápido y usa un 43 % menos de RAM en FFmpeg que 1080p:** a 720p `libx264` va a **1,88× tiempo real** (10,65 s para 20 s) y su árbol de procesos consume **338 MB** de RAM pico; a 1080p baja a **0,90× tiempo real** (22,17 s) y **598 MB** de RAM pico.
- **El proxy a 360p reduce un 45 % el tamaño del archivo (1,27 MB frente a 2,31 MB en 20 s) y un 56 % los píxeles que decodifica y sombrea el visor WebGL2:** aunque el tiempo de codificación con `preset=veryfast` solo baja un 11 % (3,85 s frente a 4,31 s porque la decodificación del origen 1080p domina), en la vista previa un fotograma 360p (640×360 = 230 400 píxeles) requiere **2,25× menos ancho de banda de texturas y sombreadores en la GPU integrada** que un proxy 540p (960×540 = 518 400 píxeles) y **9× menos** que el original 1080p.
- **La huella base de memoria (Python 52 MB + Electron 349 MB ≈ 401 MB) cabe holgadamente en 8 GB de RAM** siempre que los trabajadores pesados (FFmpeg, `faster-whisper`, `llama-server`) no se ejecuten todos a la vez: la suma en el peor caso secuencial con perfil básico (`Python 52 MB` + `Electron 349 MB` + `whisper-small 666 MB` ≈ **1,07 GB**) deja margen incluso en equipos de 8 GB.

**Propuestas (no implementadas):**
1. **Activar por defecto `whisper-small` (`compute_type="int8"`, `cpu_threads=min(4, cores)`) en el perfil «Básico» (ADR-0017):** evita que el primer intento de subtitular 10 min en un portátil sin GPU dedicada tarde más de 20 minutos y consuma casi 1,9 GB de RAM.
2. **Usar proxies de 360p (`PROXY_HEIGHT = 360`) y ofrecer «Crear proxy al importar» activado por defecto en el perfil «Básico»:** reduce a menos de la mitad la carga de subida de texturas (`texImage2D`) y sombreado WebGL2 en GPUs integradas Intel UHD / AMD Vega, además de ahorrar un 45 % de espacio en la caché de derivados.
3. **Limitar la cola de trabajos en segundo plano a 1 tarea pesada simultánea en el perfil «Básico»:** impedir que una generación de proxies (`libx264`, ~340–600 MB) y una transcripción (`whisper-small`, ~666 MB) compitan al mismo tiempo por los 4 hilos de CPU y la RAM disponible.


