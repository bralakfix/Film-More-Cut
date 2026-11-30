# ADR-0001 · Línea de tiempo, edición reversible y render (Fase 2)

Fecha: 2026-10-20 · Estado: aceptada

## Decisiones

1. **Un clip de vídeo lleva el audio de su medio.** `params.mute_audio` lo silencia; el silencio, el solo y el volumen de la pista también actúan sobre él. Alternativa descartada: separar siempre audio y vídeo en clips enlazados (más pistas, más operaciones, más ocasiones de desincronizarlos). «Separar audio» podrá añadirse después como una operación.
2. **`tracks[0]` es la fila de arriba y, en vídeo, la capa superior.** Las pistas de vídeo nuevas se insertan arriba; las de audio, música y voz, abajo.
3. **Todos los tiempos caen sobre la rejilla de fotogramas del proyecto** (enteros en flicks). Las operaciones ajustan al fotograma más cercano; el validador rechaza lo que no esté alineado.
4. **Los fps del proyecto solo se pueden cambiar con la línea de tiempo vacía.** Cambiarlos con clips obligaría a reajustar todos los instantes y podría crear solapes. La resolución sí se puede cambiar siempre. El primer vídeo añadido fija fps y resolución del proyecto (como hacen los editores habituales).
5. **Toda edición es un parche JSON con su inverso**, calculado por `apply_edit` y validado por `validate_semantics` antes de guardarse. La misma validación protege las ediciones futuras de la IA y de los comentarios.
6. **El backend es estricto y la interfaz limita.** El backend rechaza solapes, recortes fuera del medio o pistas bloqueadas con un mensaje claro; la interfaz replica esas reglas al arrastrar (`math.ts`) para que el usuario no llegue a verlas.
7. **Render: una entrada de FFmpeg por clip con `-ss`/`-t`** (búsqueda precisa sin decodificar desde el principio), lienzo negro y un `overlay` por clip activo solo en su ventana de tiempo, audio retrasado con `adelay` en muestras, mezcla con `amix normalize=0` y limitador. Los instantes se pasan como fracciones de flick. El grafo se escribe en un archivo (`-/filter_complex`) para no chocar con el límite de longitud de la línea de comandos de Windows.
8. **El archivo se escribe como `.partial` y se renombra al verificarlo.** Un cancelado, un fallo o una verificación fallida no dejan archivos con el nombre final ni temporales.
9. **Codificador por defecto: x264 en CPU.** NVENC es ~2× más rápido pero genera archivos ~70 % mayores a igual «calidad» (ver `docs/RENDIMIENTO.md`); se ofrece como opción, no se impone.
10. **Los comentarios se anclan al tiempo de origen del medio** (con el clip como pista secundaria), no al segundo del montaje, para que sigan señalando el mismo contenido cuando se mueva, recorte o elimine material. Si la sección desaparece, el comentario queda «huérfano» en su última posición.

## Limitaciones conocidas de esta decisión

- Sin velocidad variable ni keyframes todavía (el modelo ya los admite; el validador rechaza `speed ≠ 1`).
- El grafo de FFmpeg crece con el número de clips; con cientos habrá que renderizar por segmentos (Fase 8).
- La vista previa usa elementos `<video>` del navegador y el render usa FFmpeg: pueden diferir en detalles de color o de escalado. La vista previa exacta con FFmpeg está prevista.
- En vídeo sin metadatos de color, el render marca la salida como BT.709 sin reinterpretar la entrada. La gestión de color real llega en la Fase 5.
