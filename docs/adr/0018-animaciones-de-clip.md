# ADR-0018 · Animaciones de entrada, salida y bucle de un clip

**Fecha:** 2026-11-29 · **Estado:** aceptada (etapa R3-1)

## Contexto

Queremos presets de animación que se apliquen a un clip con un clic, como en muchos editores de vídeo: uno de **entrada** al principio, uno de **salida** al final y uno de **bucle** en el resto. Tienen que verse igual en el visor y en la exportación, seguir al clip al recortarlo o dividirlo, y deshacerse en un paso.

## Decisión

1. **Una animación se convierte en keyframes.** Sus curvas se escriben en `clip.automation` (`opacity`, `x`, `y`, `zoom`, `rotation`). El visor y la exportación ya dibujan keyframes con la misma curva (`automation.py` y `render/automation.ts`), así que no hay motor nuevo ni dos implementaciones que puedan diferir.
2. **El clip guarda una copia del preset** en `clip.animations[in|out|loop]`: id, nombre, duración y curvas. El proyecto no depende de que el preset siga instalado, y cambiar un preset no altera los proyectos hechos.
3. **Se regeneran al final de cada operación** (`_refresh_animations` en `apply_edit`). Las curvas están en tiempo normalizado dentro de su tramo, así que al recortar, alargar o cambiar la velocidad, la entrada sigue en el principio y la salida en el final.
   - **Al dividir:** la entrada queda en la parte izquierda y la salida en la derecha, como los fundidos. El bucle queda en las dos.
   - **Al quitar rangos:** la entrada queda en el primer trozo y la salida en el último.
4. **Valores relativos.** `x`, `y` y `rotation` se suman al valor del clip; `opacity` y `zoom` lo multiplican.
   - El valor del clip es el de sus keyframes propios o, si no tiene, su valor fijo.
   - Los keyframes propios de un parámetro que se empieza a animar se guardan en `animations.base`. Los que caen fuera de los tramos animados se conservan, y al quitar la animación vuelven tal cual.
5. **Continuidad por contrato del preset.** Una entrada termina en el valor neutro, una salida empieza en él y un bucle empieza y termina en él. Así los tramos encajan sin saltos.
   - Si la entrada y la salida no caben en el clip, se acortan en proporción hasta tocarse.
   - El bucle usa un número entero de ciclos y estira o encoge un poco su periodo para terminar justo donde empieza la salida.
6. **Un parámetro animado no se edita a mano:** las operaciones de keyframes lo rechazan con el nombre de la animación que lo controla. También lo rechazan el reencuadre y el seguimiento, que usan esas mismas operaciones.
7. **Presets como datos.** Son archivos JSON en `config/animations/presets/`, validados por `schemas/animation-preset.schema.json` y por `animations.check_preset`. El servicio los lista en `GET /api/animations/presets`. La operación `clip.animate` llega a la API con el id del preset, y el servicio le pasa al motor el preset completo.

## Límites conocidos

- **No hay animaciones que encojan el clip:** `zoom` no baja de 1, porque FFmpeg no cambia de tamaño un fotograma a mitad de clip. «Aparecer desde un punto» o «encoger al salir» no se ofrecen hasta resolverlo.
- **Dentro de un tramo animado**, el valor propio del clip se toma solo en los puntos del preset. Los keyframes propios que caen dentro del tramo no se conservan tal cual.
- **Solo clips de imagen y vídeo.** Las animaciones de títulos y gráficos, que se dibujan como escenas, no están disponibles todavía: `clip.animate` lo dice al intentarlo.
- **Choques con otras reglas:** se aplican las de siempre.
  - Un clip con una transición no admite opacidad ni posición animadas.
  - Un clip con recorte no admite zoom.
  - La operación falla con el mensaje correspondiente y no cambia nada.
- **La exportación ya se desviaba con los keyframes normales:** al animar `x`, hasta 8 px a 1080p (medido el 2026-11-29, fotograma 15 de un desplazamiento lineal). Las animaciones heredan esa desviación; no la introducen.

## Alternativa descartada

**Mezclar las animaciones al dibujar**, sin escribir keyframes. Habría que tocar la exportación (`render/plan.py`, en tres sitios), el recorte de vistas previas (`render/excerpt.py`) y el visor, y mantener dos implementaciones nuevas iguales. Generar keyframes reutiliza lo que ya está probado.
