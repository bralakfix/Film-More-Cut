# ADR-0013 · Grupos de clips (formato v3), guardar fotograma, capítulos, lotes, LUT, efectos temporales, color automático y corrección de subtítulos (Fase 10b)

Fecha: 2026-10-26 · Estado: aceptada

La Fase 10b sale de una investigación de funciones adicionales y el usuario la aprobó entera. Para agrupar clips eligió un formato de proyecto v3 con migración y copia previa. No se descarga ningún modelo: se usan el FFmpeg incluido, el motor de escenas y el Qwen3-8B que ya estaba instalado.

## Decisiones

1. **Grupos en el documento, formato v3.**
   - El clip tiene un campo opcional `group`. Los clips con el mismo valor, de cualquier pista y momento, se seleccionan, mueven, copian y eliminan juntos. Recortar, dividir o cambiar la velocidad sigue siendo de cada clip.
   - **El grupo y el vínculo se siguen en cadena:** al mover un clip agrupado se mueve también el audio vinculado a cualquier miembro (`_with_companions` en el motor, `companionIds` en la interfaz, con la misma regla).
   - **Agrupar clips que ya tienen grupo funde los grupos.** Un grupo que se queda con un solo clip deja de serlo, igual que los vínculos.
   - **Pegar renombra el grupo:** la copia es un grupo propio.
   - **Formato:** sube a v3 aunque un v2 ya sea válido, como se hizo con la v2. Así el editor 0.13 rechaza un proyecto con grupos en vez de abrirlo y perderlos. Al abrir un v2 se guarda la copia íntegra previa (`antes-de-migrar-v2`).
2. **Guardar el fotograma con el mismo plan de exportación, en una ventana.**
   - Para no renderizar desde el principio del montaje se toman solo los clips de imagen que cubren el instante, más los dos lados de una transición. Se desplazan para que la ventana empiece en 0 y se saca el último fotograma a PNG.
   - **A un clip que empieza mucho antes se le quita la cabeza**, como al dividirlo: queda a 2 s del instante, con la automatización recortada. No se hace si el fundido de entrada sigue en curso o si tiene una transición de entrada, porque eso cambiaría la imagen.
   - **Comprobado** frente a renderizar desde 0 en 4 instantes, con fundido, rotación, opacidad, posición animada y otra capa encima: diferencia máxima de 2 niveles.
3. **Capítulos desde los marcadores.**
   - **Reglas:** cada marcador abre un capítulo hasta el siguiente. Si el primero no está en 0 se añade «Inicio». Se ignoran los marcadores a menos de 1 s del anterior o del final.
   - **Exportación:** un archivo FFMETADATA con `-map_chapters` en MP4, MOV y MKV, también en la exportación por segmentos (en el paso final de unión). En WebM, GIF y audio se rechazan antes de empezar.
   - **Barra opcional:** es un gráfico (escena del motor de gráficos) con un tramo por capítulo, el avance animado y el título del capítulo actual. Es una operación deshacible y se ve igual en la vista previa y en la exportación.
4. **Lotes validados antes de encolar.** `start_exports` prepara y comprueba todas las exportaciones (documento, ajustes, plan y espacio) y solo entonces las encola, hasta 10. Si una no es posible no se encola ninguna. Los nombres repetidos reciben nombres libres al terminar.
5. **Exportar la LUT = la tabla que ya usa la exportación** (`bake` + `to_cube`, 33³), escrita en la carpeta de exportación. Si el clip no tiene color, se rechaza.
6. **Efectos temporales con vista previa «none».**
   - **El esquema** del manifiesto de plugins admite `preview: "none"`: el efecto no se ve en la vista previa (su sombreador deja pasar la imagen) y la interfaz lo avisa.
   - **Efectos nuevos:**
     - quitar parpadeo (`deflicker`) y desenfoque de movimiento (`tmix`), con vista previa «none»;
     - grano de película (`format=yuva420p,noise` sobre la luminancia, temporal), con vista previa aproximada (grano fijo).
   - **Filtros:** `deflicker` y `tmix` entran en la lista cerrada (son filtros puros; `noise` ya estaba).
7. **Color automático estadístico, prudente.**
   - **Balance de blancos:** con los píxeles casi grises (diferencia entre canales < 0,22). Solo si son al menos el 2 % de la imagen, y como mucho ±60.
   - **Exposición:** lleva la mediana de luminancia a 0,45 sin quemar el percentil 99, con un máximo de ±1 paso.
   - **Contraste:** reparte los niveles entre los percentiles 1 y 99, entre −20 y +30.
   - **Uso:** se analizan 5 fotogramas por clip. La intensidad es regulable (80 % por defecto) y solo se cambian esos cuatro ajustes, en una operación deshacible.
   - **Lo que se prueba es que el resultado no dependa del tinte ni de la exposición de partida.** Las imágenes sintéticas no son «correctas» por sí mismas, así que no se puede medir contra un ideal.
8. **Corrección ortográfica filtrada.**
   - El modelo local propone, por lotes de 20 subtítulos y con salida restringida por esquema JSON, el texto corregido de cada uno.
   - **Filtro:** solo se aceptan cambios pequeños. Las palabras se comparan sin tildes ni mayúsculas, con un parecido de al menos 0,6, como mucho un 40 % de palabras cambiadas y ±2 palabras de longitud; el resto se descarta como reescritura.
   - **Nada se aplica solo.** Lo aceptado se aplica con `caption.edit_text`, que conserva los tiempos de las palabras iguales, en una operación. Si un subtítulo cambió desde la revisión, se omite.
9. **Arreglo de un fallo antiguo** (Fase 4), destapado por la prueba de propiedades.
   - **El fallo:** `word_range` podía proponer quitar una palabra dejándola cubierta menos de la mitad, cuando ningún borde de fotograma la separa de una vecina de pocos milisegundos.
   - **Ahora:** ese corte no se propone.

## Consecuencias
- **Operaciones nuevas:** `clip.group`, `clip.ungroup`.
- **Rutas nuevas:**
  - `/api/project/frame`
  - `/api/project/chapters/bar`
  - `/api/project/export/batch`
  - `/api/color/auto`
  - `/api/color/export-lut`
  - `/api/captions/proofread` y `/apply`
- **Trabajo nuevo:** `captions.proofread`.
- **Pruebas:** `test_phase10b.py`, `test_phase10b_proofread.py` y `tests/ui/phase10b.test.ts`. La medida con el modelo real se omite si no está instalado.
- **Instalador:** el 0.13.0 no incluye la Fase 10b, y los proyectos v3 no se abren con él.
