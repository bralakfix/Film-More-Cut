# ADR-0016 · Secuencias anidadas (clips compuestos)

Fecha: 2026-11-03 · Estado: aceptada · Decisión 2 del plan: el usuario eligió el **anidado real** (no el «aplanado al exportar»).

## Contexto

Faltaba lo último de la Fase 11: agrupar varios clips en uno solo («clip compuesto»), moverlo, recortarlo, transformarlo o darle efectos como un todo, y poder abrirlo para editar lo de dentro. Es el cambio más arriesgado del plan porque toca el formato del proyecto, las operaciones, la exportación y el visor.

## Decisiones

1. **Formato del proyecto, versión 4.**
   - `doc.sequences`: lista de secuencias, cada una con `{id, name, tracks}` (las pistas tienen el mismo formato que las de la línea de tiempo).
   - Un clip compuesto es un clip de una pista de **vídeo** con `sequence` igual al id de una secuencia y `media_id` nulo. `source_in` es el instante de la secuencia en el que empieza; la velocidad funciona igual que en un vídeo.
   - La migración de la v3 a la v4 no cambia nada (todo es opcional), pero sube la versión: un editor anterior rechaza el proyecto en vez de estropearlo. Como en cada migración, antes se guarda una copia del `.vedit`.
   - **Validación:**
     - ids de pistas y clips únicos en todo el proyecto (también dentro de las secuencias);
     - nombres de secuencia únicos;
     - sin ciclos y como mucho **4 niveles** de anidado;
     - un compuesto no admite estabilización, multicámara, audio limpio ni mosaico de caras, porque necesitan un medio. Se aplican a los clips de dentro.
2. **Editar dentro: alcance (`sequence`) en vez de operaciones nuevas.**
   - Las operaciones de clips, pistas, transiciones y gráficos aceptan `sequence`. `apply_edit` les da una vista del documento con las pistas de esa secuencia como línea de tiempo y, al terminar, las devuelve a la secuencia.
   - Así todas las herramientas (recortar, dividir, pegar, velocidad, keyframes…) valen dentro sin reescribirlas.
   - Las del proyecto (marcadores, subtítulos, medios, ajustes) se rechazan dentro con `timeline.not_in_sequence`.
   - **Operaciones nuevas** (en `timeline/nesting.py`):
     - `clip.compound`: los clips elegidos, más los vinculados o agrupados con ellos, pasan a una secuencia nueva. Cada pista conserva su tipo, nombre, volumen y panorámica, y el compuesto ocupa el mismo tramo en la pista de vídeo más alta de la selección.
     - `clip.uncompound`: devuelve los clips a su sitio, recortados al tramo que mostraba el compuesto. Si otra copia usa la misma secuencia, los copia con ids nuevos.
     - `sequence.rename`.
   - Una secuencia que ya no usa ningún compuesto se quita sola. Deshacer la recupera.
3. **Exportación con intermedios sin pérdida** (`render/nested.py`).
   - Cada secuencia usada se renderiza antes, de la más interna a la de fuera, con el mismo plan que la exportación. El resultado es un **FFV1 con transparencia + audio PCM en MKV** del tamaño y los fps de la exportación.
   - Después, cada compuesto es un clip normal de ese archivo. Su transformación, opacidad, fundidos, fusión, efectos, color, velocidad y transiciones se aplican al conjunto con el código que ya existía.
   - Lo que la secuencia no cubre queda transparente.
   - **Caché:** los intermedios van a la caché de exportación con una clave de su contenido (pistas, medios usados con su huella, duración, tamaño, fps y ajuste) y se reutilizan si no cambió nada.
   - **Comprobaciones antes de encolar:** `build_plan` aplana el documento con las rutas que tendrán los intermedios.
   - Exportar, vista previa renderizada, guardar fotograma, estimar tamaño y los medidores del montaje renderizan antes los intermedios que falten.
   - **Alternativa descartada:** desplegar los clips de dentro en el grafo de la exportación. Un ajuste de grupo (girar, escalar u opacar el conjunto) no se puede repartir exacto entre los clips, y el código de transiciones, máscaras y fusión no tendría que cambiar con los intermedios.
4. **Visor: despliegue con ajustes de grupo compuestos** (`render/nested.ts`).
   - El reproductor sigue siendo uno por clip. Cada compuesto se sustituye por sus clips, colocados en el tiempo del montaje en pistas propias justo encima de la suya.
   - La posición, la escala, el giro y la opacidad del compuesto se componen con los de cada clip: P′ = P + R·s·P_c, s·s_c, r + r_c y α·α_c. El volumen se suma en dB.
   - Si el resultado no es exacto, el visor lo dice con un aviso y «Renderizar» lo muestra tal cual. Pasa cuando:
     - el compuesto tiene color, efectos, máscara, recorte, volteo, fusión, fundidos, transición o keyframes propios;
     - un clip de dentro anima lo que el grupo cambia;
     - un clip de dentro puede salirse del cuadro: al exportar, lo que sobresale se pierde antes de mover o escalar el compuesto, y el visor no recorta.
   - **Interfaz:**
     - «Crear clip compuesto» en el menú del clic derecho;
     - doble clic, o «Abrir», para editar dentro, con una barra de ruta («Montaje principal › …») para volver;
     - «Deshacer el compuesto» y el nombre, en el inspector.
   - Dentro, el estado del proyecto ve las pistas de la secuencia: todos los paneles editan lo de dentro y la interfaz añade `sequence` a las operaciones.

## Consecuencias

- **Coste:** cada nivel de anidado añade un render previo y espacio en disco (el FFV1 a 1080p ocupa mucho; medidas en [RENDIMIENTO](../RENDIMIENTO.md)). La caché lo amortiza mientras no cambie la secuencia.
- **Diferencias de imagen medidas:**
  - Con un compuesto sin ajustes la imagen exportada es idéntica a la de los clips sueltos (diferencia 0 en la prueba).
  - En bordes duros sobre transparencia, el color se submuestrea (4:2:0) dos veces, en el intermedio y en la salida. Una franja de 1–2 px puede variar: 1,5 % de los píxeles en la prueba del cuadro girado, con una media de 0,8 sobre 255.
- **Límites:**
  - Dentro de un compuesto los modos de fusión se exportan como «normal», porque el intermedio lleva transparencia. Lo avisa el inspector al editar dentro, y el informe de la exportación lo anota en `nested.warnings`. Los avisos del plan todavía no se muestran en la ventana de exportar, y esto ya pasaba antes.
  - Los subtítulos y marcadores son del montaje principal: los subtítulos automáticos de los clips que entran en un compuesto no se proyectan.
  - «Separar audio» no vale en un compuesto.
  - Las copias de un compuesto comparten la secuencia: editar dentro cambia todas.
- Los proyectos v4 no se abren en instaladores anteriores.
