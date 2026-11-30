# ADR-0008 · Funciones avanzadas sin modelo nuevo (Fase 9)

Fecha: 2026-10-22 · Estado: aceptada

La Fase 9 de la especificación es una lista abierta (diarización, alineación forzada, ruido por modelo, reencuadre por caras, seguimiento, VLM, imágenes, rampas, máscaras avanzadas, versiones alternativas). Se preguntó al usuario con tamaño y licencia de cada modelo y se decidió: **implementar solo lo que no necesita un modelo nuevo** y dejar el resto documentado. Hecho: rampas de velocidad, máscaras avanzadas, seguimiento de movimiento y versiones alternativas automáticas. Único paquete nuevo: OpenCV (Apache-2.0, 124 MB instalado).

## Decisiones

### Rampas de velocidad
1. **Una rampa es una sucesión de clips contiguos de velocidad constante.** Todo lo que ya entiende la velocidad constante —mapeo de tiempos, subtítulos, audio con el tono conservado, transiciones, exportación por segmentos— funciona sin tocarlo (frente a un clip con curva de velocidad, que habría obligado a reescribir todos esos mapeos). Hasta 64 escalones (16 por defecto), nunca menos de 2 fotogramas cada uno; un clip corto usa menos.
2. **Los puntos se dan sobre el material** (`at` 0–1 del tramo de origen), no sobre el tiempo del montaje: «frena a mitad del clip» sigue siendo a mitad del clip aunque cambie su duración. Interpolación lineal o suave entre puntos.
3. **Continuidad exacta:** el origen de cada escalón es donde acaba el anterior (sin huecos ni repeticiones) y el último se queda con el resto. Los keyframes del clip se reparten entre los escalones siguiendo al contenido; los fundidos de entrada y salida quedan en el primero y el último; la transición de entrada, en el primero.
4. **Subtítulos:** una palabra que cruza el borde entre dos escalones se muestra en el que empieza (los bordes de una rampa no «parten» palabras como un corte normal).
5. **Rehacer/quitar:** `clip.speed_ramp` sobre un clip ya en rampa une sus escalones y vuelve a calcular; `clip.speed_ramp_clear` los une a velocidad constante. Cada escalón guarda los puntos con los que se creó (para volver a editarlos). Cambiar la velocidad constante de un escalón se rechaza con un motivo claro.
6. **Medido:** al exportar una rampa 1×→3× de un video con un destello y un pitido por segundo, cada destello cae donde la rampa pone ese material (±0,02 s) y cada pitido a menos de 2 fotogramas de su destello.

### Máscaras avanzadas
7. **Seis formas** (rect y elipse originales sin cambios, más rectángulo redondeado, polígono regular, estrella y polígono libre) y hasta 4 formas extra que se **suman, restan o intersecan**, con borde suave por forma e inversión. Las nuevas se calculan con distancia con signo (en unidades del lado menor del fotograma); las originales conservan su fórmula exacta.
8. **La misma fórmula en la exportación (numpy → PGM) y en la vista previa (TypeScript → textura)**, comparadas con valores de referencia generados por Python (9 casos, ≤ 1/255). Rect y elipse sueltos siguen usando el shader.
9. **Coste acotado:** las formas con muchos bordes se calculan a 1/2–1/4 del tamaño (trabajo ≤ 6 M de píxeles×bordes) y FFmpeg las escala; de 1,3–4,6 s a 0,13–0,4 s a 1080p (RENDIMIENTO.md).

### Seguimiento de movimiento
10. **OpenCV CSRT/KCF** (opencv-contrib-python-headless, sin modelos de IA). El usuario marca un cuadro en el cabezal; el seguidor lo sigue hacia delante hasta el final del clip sobre fotogramas a 320 px de ancho, **una muestra por fotograma del proyecto** (con la velocidad del clip ya aplicada). Si pierde el objeto más de 10 fotogramas seguidos, se detiene y lo dice: no inventa una trayectoria.
11. **El resultado no cambia el proyecto**: se guarda en `tracks/<id>.json` junto al proyecto. Aplicarlo es UNA operación deshacible (`batch`): «pegar un gráfico al objeto» (keyframes de posición X/Y del clip elegido, partiendo de donde el usuario lo puso, con el desplazamiento convertido a fracciones del lienzo según el aspecto de la imagen y la escala del clip) o «seguir con el zoom» (zoom fijo y keyframes de foco). Se suaviza (media móvil, 5 fotogramas por defecto) y se simplifica (Douglas-Peucker: una recta son 2 keyframes).
12. **Límites declarados:** el clip seguido no puede tener zoom ni keyframes de posición al pegar un gráfico (el mapeo ya no sería exacto: se avisa); solo hacia delante; ajuste «contain». Medido: el gráfico azul pegado al objeto cae a < 3 % del objeto en el video exportado.

### Versiones alternativas
13. **Una versión es una instantánea de la línea de tiempo** guardada en el proyecto (`versions`, hasta 20): manual, corta o limpia. Restaurar es una operación deshacible y **no borra** la versión; exportar una versión usa el exportador de siempre con la línea de tiempo sustituida, sin tocar el montaje.
14. **Limpia:** el análisis «ajustado» de la Fase 4 (pausas confirmadas por el silencio real del audio, muletillas, repeticiones y falsos arranques; sin lo que pide revisión). **Corta:** lo anterior y, si todavía pasa del objetivo, se quitan **frases enteras** de la menos a la más importante (la primera y la última nunca) hasta llegar a la duración pedida (+2 %). Si no se llega, sale lo más corta posible y lo dice.
15. **Puntuación de las frases:** heurística sin modelo (contenido frente a relleno, longitud, cifras, muletillas de apertura) o, si se pide, el Qwen3-8B ya instalado con salida JSON obligada a una calificación por frase (sin esa obligación devolvía una lista vacía). La calificación del modelo no está validada con un conjunto real: en la prueba puso 1 a «Primero instala el paquete…» y 5 a «El servidor necesita 8 gigas…».
16. **Todas las pistas se cortan por igual** (cerrando huecos) para que la versión siga sincronizada.

## Pendiente (no implementado, a petición del usuario)
- **Diarización de hablantes** (sherpa-onnx + segmentación pyannote + embeddings; decenas de MB, MIT/Apache a verificar por archivo), **reencuadre por caras** (YuNet, 0,23 MB, MIT) y **reducción de ruido por modelo** (DeepFilterNet3 ONNX, 8–16 MB, MIT o Apache-2.0): pequeños y permisivos; quedan para una fase posterior.
- **VLM** (Qwen3-VL-4B Q4 ~3 GB + proyector, Apache-2.0 por los listados), **generación de imágenes** (SD 1.5/SDXL, 2–7 GB, OpenRAIL-M con restricciones de uso, muy lenta en la GTX 1080) y **alineación forzada** (wav2vec2/MMS ~1,2 GB; MMS es CC-BY-NC).

## Limitaciones conocidas
- Una rampa sobre un clip sin subtítulos o con subtítulos parciales funciona, pero los bordes entre escalones pueden estar a ±1 fotograma de lo ideal (la velocidad cambia a saltos de ≤ ~10 %).
- Las máscaras no tienen keyframes; el seguimiento mueve gráficos, no máscaras.
- Las versiones guardan solo la línea de tiempo (no subtítulos ni ajustes): se comparten los del proyecto.
