# ADR-0012 · Relocalizar medios, formatos de exportación, estabilizar, escenas, reproducción inversa y marcadores (Fase 10, parte 2)

Fecha: 2026-10-25 · Estado: aceptada

Segunda parte de la Fase 10 del plan de desarrollo (puntos 3 a 6), pedida por el usuario tras la parte 1 ([adr/0011](0011-transformaciones-vinculos-y-colocacion.md)). No se descarga ningún modelo: todo usa el FFmpeg 8.1.3 que ya trae el programa (`vidstabdetect`/`vidstabtransform`, `scdet`, `reverse`/`areverse`, `libvpx-vp9`, `libopus`, `libmp3lame`, `palettegen`/`paletteuse`, comprobados en `ffmpeg -filters` y en las exportaciones de las pruebas). El esquema sigue en la versión 2: lo nuevo es opcional.

## Decisiones

1. **Relocalizar medios por identidad, no solo por nombre.** Un archivo encontrado es «el mismo» si coincide la huella o, como la huella incluye la fecha y cambia al copiar a otra unidad, si coinciden tamaño, duración y formato de las pistas (códec, dimensiones, canales).
   - **Buscar en una carpeta:** recorrido recursivo, por nombre (sin distinguir mayúsculas) y luego identidad, con un tope de 50 000 archivos. Todo lo encontrado se aplica como **una sola operación deshacible** («Relocalizar N medios»).
   - **Un archivo distinto** (otra huella y otra forma) solo se acepta con confirmación explícita (`allow_different`), y nunca de otro tipo (un audio no sustituye a un vídeo). Así un archivo con el mismo nombre y otro contenido no se toma por error.

2. **Formatos de exportación como «contenedores» con su tipo.** `CONTAINERS` define MP4, MOV, MKV y WebM (vídeo), GIF (animación) y WAV, FLAC, MP3 y M4A (solo audio), con el códec de audio y de subtítulos de cada uno.
   - **El formato manda sobre el plan:** solo audio no construye la parte de imagen, el GIF no lleva sonido, y las combinaciones imposibles se rechazan antes de empezar (p. ej. pista de subtítulos en un GIF, subtítulos grabados en un audio).
   - **WebM** es VP9 + Opus por CPU, con el audio a 48 kHz, como exige Opus.
   - **GIF:** la paleta se calcula para el propio montaje (`palettegen` + `paletteuse` en el mismo grafo).
   - **Exportación por segmentos solo en MP4:** es donde está probada la unión sin recodificar.
   - **La verificación final** se adapta al formato: códec esperado, sin pista de imagen en los de audio, frecuencia de muestreo real.

3. **Estabilizar en dos pasos.**
   - **Análisis:** `vidstabdetect` es un trabajo de la cola, cancelable. Analiza el tramo del clip más 2 s de margen a cada lado y guarda el `.trf` junto al proyecto (`estabilizacion/`); un análisis ya hecho se reutiliza.
   - **Aplicación:** se guarda como parámetro del clip, `stabilize: {file, from, to, smoothing}`, en una operación deshacible. El suavizado (1–100 fotogramas) se cambia sin volver a analizar.
   - **Exportación:** como los movimientos del `.trf` van por número de fotograma, la entrada del clip empieza en `from`. Luego se aplica `vidstabtransform` (con `optzoom=1`, para que no se vean bordes) y se descarta lo anterior al clip (`trim`) antes de la velocidad, el ajuste y el resto. El sonido del clip usa su propia entrada normal.
   - **Reglas:**
     - si el clip sale de lo analizado, por ejemplo al alargarlo más allá del margen, la validación lo rechaza y pide volver a estabilizar;
     - no se combina con transiciones ni con fotogramas congelados.
   - **La vista previa no muestra la estabilización** (limitación documentada).

4. **Escenas con `scdet`** sobre una versión reducida a 320 px de ancho. Se descartan los cortes a menos de 0,5 s del anterior o de los bordes, y se devuelven en tiempo del medio y del montaje.
   - **No se aplica nada solo:** la interfaz ofrece dividir el clip en esas escenas (operación nueva `clip.split_at`, varios cortes en una sola operación, también en los clips vinculados) o guardarlas como secciones del medio con origen `scene`.

5. **Reproducción inversa como medio derivado.** Se genera una copia del tramo (clip ± 2 s) al revés en `invertidos/`, y el clip pasa a usarla (`clip.reverse`, deshacible).
   - **El medio derivado** lleva `reversed_from` y `reversed_range {from, to}`. El instante r de la copia es `to − r` del original, así que el clip [s0, s1) pasa a [to − s1, to − s0) y muestra el mismo material al revés.
   - **Volver a invertir** devuelve el clip al original al momento, sin generar nada.
   - **Imagen por trozos:** `reverse` guarda en memoria todos los fotogramas que invierte. La imagen se invierte por trozos de fotogramas enteros que caben en 512 MiB (unos 5,7 s a 1080p30) y se unen en orden inverso sin recodificar.
   - **Sonido:** se invierte entero en PCM, exacto a la muestra, y se codifica una sola vez al unir, sin huecos entre trozos.
   - **Codificador:** H.264 por NVENC si es el elegido, o libx264.
   - **Reglas:**
     - no se invierten clips vinculados (su audio separado quedaría al derecho), rampas, fotogramas congelados, clips estabilizados ni con audio limpio por modelo;
     - quitar el medio original quita también sus copias invertidas, y se rechaza si alguna está en uso.

6. **Marcadores en `timeline.markers`.** Cada uno tiene id, tiempo ajustado a fotograma, nombre (≤ 200), uno de 8 colores y comentario (≤ 2000), con operaciones `marker.add/update/delete` deshacibles.
   - **Son independientes de los comentarios**, que son notas de revisión ancladas al contenido.
   - **Los marcadores no se mueven** al recortar o desplazar clips: señalan un instante del montaje.
   - **Las versiones guardadas** los incluyen y, al restaurar, los recuperan; las versiones generadas sin marcadores conservan los actuales.
   - **Atajos:** M añade uno en el cabezal (si ya hay uno ahí, lo abre); Mayús+M edita el del cabezal o el anterior; Mayús+↑/↓ salta entre ellos.

## Consecuencias
- Se añaden las operaciones `clip.stabilize`, `clip.split_at`, `clip.reverse` y `marker.*`, los trabajos `media.stabilize`, `media.scenes` y `media.reverse`, y las rutas `/api/project/media/relocate`, `/api/project/media/{id}/relink` y `/api/project/clips/{id}/{stabilize|scenes|reverse}`.
- **Archivos nuevos junto al proyecto:** `estabilizacion/*.trf` e `invertidos/*.mp4`. No se borran al deshacer (se reutilizan si se vuelve a pedir lo mismo).
- **Pruebas:** `test_phase10_export.py`, `test_phase10_relink.py`, `test_phase10_tools.py` y `tests/ui/phase10_markers.test.ts`. Comprueban resultados medidos:
  - temblor sintético de 27,5 a 4,4 px por fotograma;
  - cortes a ±1 fotograma;
  - los 90 fotogramas invertidos en orden con varios trozos;
  - destellos y pitidos en su sitio tras invertir;
  - códecs y sincronía de cada formato.
