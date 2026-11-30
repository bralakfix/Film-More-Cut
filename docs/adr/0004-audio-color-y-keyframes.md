# ADR-0004 · Audio, color, keyframes y velocidad (Fase 5)

Fecha: 2026-10-22 · Estado: aceptada

## Decisiones

### Audio
1. **Cadena fija por clip** (`engine/audio/filters.py`): pasa-altos/bajos → muescas de zumbido (50/60 Hz y armónicos) → reducción de ruido (`afftdn`) → ecualizador (graves/medios/agudos) → compresor; después fundidos, volumen y keyframes. Los parámetros son planos y validados en `clip.params`; sin ellos la cadena está vacía.
2. **Reducción de ruido con el ruido medido.** `afftdn` con seguimiento automático (`tn=1`) reducía ~2 dB; con el suelo de ruido real del clip (`nf`) reduce ~11–16 dB. Al activar la función el backend mide el ruido de fondo del clip y lo guarda (`denoise_floor_db`). La comparación A/B renderiza 8 s sin y con procesamiento y mide la diferencia.
3. **Sonoridad en dos pasadas (EBU R128).** Se mezcla solo el audio del montaje y se mide con `loudnorm`; la exportación aplica `loudnorm` en modo **lineal** (ganancia constante + límite de pico real, sin comprimir) con los valores medidos y luego mide el archivo final y lo informa. Objetivos: −14 (redes), −16 (voz), −23 (TV).
4. **Ducking como keyframes de volumen** guiado por VAD (Silero, el que ya trae faster-whisper: sin descargas). Una sola operación `audio.duck` crea las curvas; se pueden editar y la vista previa y la exportación usan la misma envolvente.
5. **Cambio de velocidad del audio con `rubberband`** (conserva el tono y los ataques: ±16 ms a 0,5× frente a −40 ms con `atempo`, que mezclaba el inicio del sonido); `atempo` queda de respaldo si el FFmpeg no lo trae.
6. **No se descargó ningún modelo en esta fase.** La reducción de ruido con modelos (RNNoise/`arnndn`, DeepFilterNet) queda para la Fase 9; no se pidió autorización porque no hizo falta.

### Keyframes
7. **`clip.automation = {parámetro: [{t, v, ease}]}`** con tiempo relativo al clip, para `volume_db` (se suma al volumen fijo), `opacity`, `x` e `y`. La escala **no** se automatiza: FFmpeg no cambia el tamaño de un fotograma a mitad de clip (comprobado); el zoom animado llega con los gráficos (Fase 6).
8. **Misma curva en exportación y vista previa:** `engine/automation.py` y `render/automation.ts` se prueban con los mismos vectores (`tests/fixtures/automation_cases.json`) y la expresión de FFmpeg se comprueba contra la curva de Python. El volumen viaja a FFmpeg como envolvente muestreada (f32, 4 kHz) multiplicada con `amultiply`; la opacidad, como máscara minúscula evaluada con `geq` y fusionada con `alphamerge` (evaluar `geq` por píxel era 12× más lento a 1080p); la posición, como expresión del `overlay`.
9. **Dividir, recortar y cortar conservan la curva.** Los puntos se reparten con valores interpolados en los bordes; un tramo con suavización cortado se sustituye por 12 tramos lineales (error < 0,3 %).

### Velocidad y congelado
10. **Velocidad constante 0,25–4× como `speed` racional del clip.** El clip dura `origen / velocidad`; trim, split, subtítulos y mapeo de tiempos usan la velocidad. **Un fotograma congelado es `speed = 0`**: un clip de duración libre que repite un fotograma y no tiene audio (se inserta desplazando los clips siguientes de su pista).

### Color
11. **Un solo modelo de color y una sola tabla.** Los ajustes (exposición y temperatura/matiz en luz lineal, sombras/altas luces, contraste, saturación, curva y LUT del usuario) se «hornean» en una **LUT 3D de 33³** (`engine/color`). La exportación la aplica con `lut3d` (trilineal) y la vista previa con una textura 3D en **WebGL2** que pide la misma tabla al backend. Así preview y export coinciden: ΔE76 medio 1,0 (máx. 2,3) medido entre el navegador y el archivo exportado.
12. **El espacio de color del origen se declara** (`setparams` con matriz, primarios, transferencia y rango; BT.709 desde 720p y BT.601 por debajo si no hay etiquetas). Los orígenes **HDR (HLG/PQ)** se pasan a SDR con tone mapping (`zscale` + `tonemap`) y se avisa. El perfil **Log** no se puede saber con certeza: se sospecha por metadatos y se pide confirmación y la LUT del fabricante (`.cube`).
13. **Balance de blancos** resuelto en luz lineal (cuentagotas y «mundo gris» sin negros, quemados ni colores saturados); los presets (incluidos y del usuario) y las sugerencias por cámara son puntos de partida editables, no calibraciones.

## Limitaciones conocidas
- Los filtros de audio no se oyen en la reproducción del editor (solo volumen, fundidos y keyframes): se comparan con A/B y se aplican al exportar.
- Pico real tras AAC: el límite es −1 dBTP antes de codificar; el archivo final puede pasarse unas décimas (medido −0,4 dBTP).
- La vista previa no aplica el tone mapping HDR.
- WebGL2 es necesario para ver el color en vivo (si falta, se muestra el video sin corrección y la exportación sigue siendo correcta).
- Un navegador puede interpretar distinto un video **parcialmente** etiquetado (SPS con primarios «sin especificar»): descubierto al verificar; con etiquetas completas o sin ninguna, vista previa y exportación coinciden.
- Pruebas con señales sintéticas (ruido blanco estacionario, voz TTS): el rendimiento con ruido real de ambiente no está medido.
- `rubberband` es GPL (válido para uso personal; revisar si se distribuye).
