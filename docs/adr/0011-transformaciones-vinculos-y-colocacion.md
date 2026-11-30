# ADR-0011 · Transformaciones del clip, audio separado y vínculos, insertar/sobrescribir y copiar/pegar (Fase 10, parte 1)

Fecha: 2026-10-24 · Estado: aceptada

Primera parte de la Fase 10 del plan de desarrollo. El usuario aprobó la decisión 1 (migrar el esquema con copia previa) y empezar por las transformaciones, insertar/sobrescribir, copiar/pegar y vincular el audio.

## Decisiones

1. **Formato del proyecto v2.** Se añade `link` al clip y parámetros nuevos (todo opcional): un documento v1 ya es válido en v2. Aun así se sube la versión: un editor antiguo rechazará el proyecto en vez de abrirlo y estropearlo, ya que rechaza los parámetros desconocidos. Al abrir un v1 se guarda una **copia íntegra del archivo antes de migrarlo** en `backups/<proyecto>/migraciones/`, o junto al proyecto si no hay carpeta de copias. Esa subcarpeta queda fuera de la rotación de copias, así que la copia no se borra sola.

2. **Transformaciones como en CSS, con el origen en el punto de anclaje.** Cada punto p de la imagen ajustada al lienzo, relativo a su centro, termina en **P + A + R(rotación)·escala·F(volteo)·(p − A)**. Parámetros:
   - `rotation`: grados, en sentido horario y animable con keyframes;
   - `flip_h` y `flip_v`;
   - `crop_left/top/right/bottom`: fracciones de la imagen;
   - `anchor_x/anchor_y`: punto de la imagen, 0,5 = centro.

   La vista previa la aplica tal cual con `transform` y `transform-origin`. La exportación recorta, voltea y gira con FFmpeg sobre el centro de lo que queda, y coloca el resultado con su centro en P + A + R·escala·F·(C − A), siendo C el centro de lo recortado.
   - **Recorte «en su sitio»:** oculta bordes sin mover lo que queda, como el efecto de recorte de Premiere. Reencuadrar ampliando ya lo hace el zoom (Ken Burns).
   - **Recorte y zoom no se combinan**, porque los dos reencuadran; la validación lo rechaza.
   - **Con zoom, el giro y el volteo se aplican a la imagen ampliada**, que tiene el tamaño del lienzo, alrededor del anclaje.
   - **Giros exactos de 90, 180 y 270° sin interpolar** (`transpose` y volteos).
   - **Otros giros con `rotate` y fondo transparente explícito** (`c=black@0`). Con `c=none`, la rotación animada dejaba estela de fotogramas anteriores: lo detectó la prueba.
   - **La transformación va tras la máscara, los fundidos y la opacidad**, como en la vista previa, donde el recorte (`clip-path`) y el volteo se aplican al elemento ya enmascarado.
   - **La forma corta de siempre se conserva:** sin giro, volteo ni anclaje, la vista previa emite el mismo CSS que antes, equivalente a la forma larga según la prueba.

3. **El audio separado es un clip del mismo medio en una pista de audio.** Una pista de audio admite ahora un medio de vídeo y usa solo su sonido.
   - **Al separar:** el clip de audio se lleva los ajustes de sonido y los keyframes de volumen; el de vídeo queda silenciado (`mute_audio`); los dos se **vinculan**.
   - **Colocación automática:** al no indicar pista, un vídeo solo va a pistas de vídeo.
   - **Sin cambio de clase:** un clip no puede pasar de una pista de imagen a una de sonido ni al revés.

4. **Vínculos.** Los clips con el mismo `link` se mueven, recortan, dividen y eliminan juntos; Alt + arrastrar (o `ignore_link`) actúa sobre uno solo.
   - **Normalización tras cada operación:** un vínculo agrupa solo clips que coinciden en el tiempo. Al dividir o cortar un par quedan varios pares, cada uno con su vínculo, y un clip que se queda solo deja de estar vinculado. Por eso solo se pueden vincular clips de pistas distintas que coinciden en el tiempo.
   - **Velocidad, rampas y fotograma congelado se rechazan en clips vinculados:** cambiarían la duración de uno solo y romperían la sincronía. Se desvincula, se cambia y se vuelve a vincular.

5. **Insertar y sobrescribir** como modos de colocar (`clip.add` y `clip.paste` con `mode`).
   - **Insertar:** divide el clip que cruza el punto y desplaza lo que sigue en la pista de destino, junto con los clips vinculados a lo desplazado aunque estén en otra pista. Con `all_tracks` lo hace en todas las pistas desbloqueadas.
   - **Sobrescribir:** recorta o parte lo que hay debajo sin desplazar nada.
   - **Modo normal:** si choca, el error sugiere los otros dos.

6. **Copiar y pegar.** El portapapeles vive en la interfaz y guarda los clips copiados (más los vinculados a ellos) con su pista de origen. Pegar conserva las distancias, vuelve a la pista de origen si existe y lo admite, y renumera vínculos y rampas.
   - **Pegar atributos** copia grupos completos: transformación, opacidad, fundidos, color, efectos, máscara y audio. El destino queda con los mismos valores y keyframes que el original, y lo que el original no tiene se quita.
   - **`mute_audio` no se pega:** al probarlo en la interfaz, pegar los atributos de una imagen quitaba el silencio de un vídeo con el audio separado, que volvía a sonar.
   - **El diálogo marca por defecto solo los grupos que el original tiene.**

## Fallos encontrados al probar (ya corregidos)
- **Rotación animada con estela:** `rotate … c=none` deja las esquinas con lo que hubiera en el búfer. Se vio comparando con la referencia (14 % de píxeles distintos) y ahora usa relleno transparente.
- **La copia previa a la migración se llamaba «v2»:** `migrate()` cambia el documento en el sitio. Ahora la versión de origen se lee antes.
- **Campos numéricos del inspector** (fallo previo a esta fase): al seleccionar otro clip con un campo enfocado, la pérdida de foco aplicaba el número que quedaba en la caja al clip recién seleccionado. Así se recortó por error un vídeo en la prueba. Ahora la edición va al clip que estaba elegido al escribir, y tras pulsar Intro no se vuelve a confirmar.
- **Pegar atributos quitaba el silencio** de un vídeo con audio separado (ver la decisión 6).
- **Atajos con eventos sin código de tecla:** se aceptan por código físico (para Ctrl+Alt/AltGr) o por letra.

## Limitaciones
- Las transformaciones no se combinan con transiciones: la ventana de la transición se compone sin la posición del clip.
- El audio separado no tiene el fundido cruzado de una transición del vídeo: corta en seco.
- **La escala no es animable** (sí la rotación, la posición, la opacidad y el zoom). El recorte y el anclaje tampoco tienen keyframes.
- La vista previa usa el ajuste «contenido» aunque el proyecto exporte con «llenar», como antes. Con «llenar», el recorte y el anclaje de la vista previa pueden diferir de la exportación.
- Un vídeo con el audio separado abre en la vista previa una conexión más con el servicio local, dentro del límite de 6 del navegador.
