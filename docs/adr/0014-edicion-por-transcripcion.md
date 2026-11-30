# ADR-0014 · Edición por transcripción: borrar palabras corta el montaje

Fecha: 2026-10-30 · Estado: aceptada

Es el punto 7 de la Fase 10 del plan. El usuario lo eligió el 2026-10-30. No usa modelos nuevos: aprovecha la transcripción de Whisper que ya existe (palabra a palabra) y la operación `timeline.remove_ranges`, que ya aplicaba los planes de la edición asistida.

## Decisiones

1. **Las palabras son las de los subtítulos proyectados sobre el montaje** (`project_cues`), con tiempos del montaje. Así lo que se ve en el texto es exactamente lo que suena en la línea de tiempo, aunque el medio esté recortado, partido o repetido. Una palabra que aparece en dos clips sale dos veces, cada una con su subtítulo (la clave es `subtítulo/palabra`).
2. **Qué tramo se corta** (`captions/textedit.py`, `word_cut_ranges`):
   - las palabras elegidas que van seguidas en el montaje forman un tramo, aunque pasen de un subtítulo a otro;
   - el tramo va del inicio de la primera palabra al **comienzo de la palabra siguiente**, para que no quede la pausa que había entre lo borrado y lo que sigue;
   - pero de esa pausa se quita **como mucho medio segundo** (`MAX_PAUSE`): un silencio largo o un tramo de música detrás no se lleva entero;
   - si es la última palabra del montaje, el tramo acaba donde acaba ella.
3. **El corte es `timeline.remove_ranges`:** en todas las pistas a la vez (la imagen, el audio vinculado y los gráficos no se desfasan), cerrando huecos y como **un solo paso deshacible** con el nombre «Cortar texto: «…»». El tramo se calcula en el servicio con el montaje del momento, no con lo que tenía la ventana: si el texto cambió entretanto, se rechaza (`transcript.unknown_word`).
4. **Interfaz:** pestaña «Cortar por texto» en Subtítulos. Clic en una palabra lleva el cabezal a ella; Mayús+clic amplía la selección; Supr (o «Cortar») corta; Esc quita la selección. La palabra que suena se subraya mientras se reproduce. Supr dentro del texto no llega al atajo del editor que borra clips.

## Consecuencias

- **Comprobado con voz real:** Whisper transcribe un audio de voz sintética es-MX, se borra una frase entera desde la API, el montaje se acorta lo esperado, Ctrl+Z la devuelve, y al **volver a transcribir el audio exportado** la frase ya no se oye y el ≥ 90 % del resto sí.
- **Precisión:** los tiempos de las palabras de Whisper pueden desviarse unas centésimas; el corte queda donde dicen esos tiempos, ajustado a fotogramas. Hay que revisarlo en el visor.
- **Límites:** los marcadores y los comentarios de la línea de tiempo no se desplazan con el corte (igual que al aplicar un plan de IA). No hay «borrar muletillas» con un clic aquí: eso lo hace la edición asistida (planes con revisión).
