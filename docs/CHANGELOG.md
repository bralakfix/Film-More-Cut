# Cambios

## Sin publicar

- **Licencias de FFmpeg (2026-12-02):**
  - **Receta de compilación:** nueva carpeta `ffmpeg-compilacion/` con los scripts, la configuración y el registro de la compilación del FFmpeg propio. Los archivos son idénticos a los del `.tar` de la Release.
  - **Otras copias de FFmpeg en el instalador:** `LICENCIAS.md` documenta las que vienen dentro de dependencias:
    - **PyAV**, con FFmpeg 9.0.2 más x264 y x265, que son GPL. Sin avisos ni fuente en la 0.19.1;
    - **OpenCV y Chromium**, LGPL 2.1, a las que les falta la fuente.
  - **Inventario de licencias:** `gen_licenses.py` anota los binarios que llevan `av` y `opencv-contrib-python-headless`.
  - **Fuente y avisos de PyAV:** preparados fuera del repositorio (`pyav-ffmpeg-9.0.2-1-fuente-completa.tar`), pero sin publicar ni incluir todavía en el instalador.

## 0.19.1 — 2026-11-30 · Nuevo nombre: Film-More-Cut

- **El programa pasa a llamarse Film-More-Cut** (antes «Editor IA»):
  - cambia en la ventana, el título, la bienvenida, el diagnóstico y el instalador;
  - el instalador propone `D:\Film-More-Cut`;
  - se mantiene el identificador interno, para que la 0.19.1 se instale encima de las versiones anteriores.
- **Fuentes oficiales:** las 14 fuentes de `assets/fonts` se sustituyen por copias oficiales de Google Fonts y de los proyectos de cada familia, con su tamaño, SHA-256 y licencia incrustada comprobados (detalle en `assets/fonts/LICENSES.md`). Los títulos se exportan igual en las pruebas.
- **Sin menciones a otras marcas:** se quitan de los comentarios del código, las pruebas y la configuración.
- **Instalador:** `Film-More-Cut-0.19.1-instalador.exe`, 268 MB, SHA-256 `9dae143678997e2fd81ccd3f64acbdb31fba8025a18241e79db1d0d04ad8c781`.
  - Prueba en limpio, todo OK: instalación en 41 s (1 005 MB); autoprueba 12/12 en 31 s; la ventana se llama «Film-More-Cut»; cierre sin procesos y desinstalación conservando los datos.
  - C: +4 MB al empaquetar y +4 MB en la prueba (actividad normal de Windows incluida).
- **Portátil:** la carpeta pasa de `entrega\Editor IA` a `entrega\Film-More-Cut`, y el ejecutable, a `Film-More-Cut.exe`. Los accesos directos al ejecutable antiguo dejan de funcionar.
  - El espejo de siempre conserva los datos: 26 proyectos, 11 GB de modelos y las bibliotecas de NVIDIA.
  - Autoprueba 12/12 en 54 s, sin procesos colgados.
- **Pruebas:** pytest 1555/1555, capas, ruff, Vitest 389/389 y tipos.

## 0.19.0 — 2026-11-30 · Biblioteca de recursos y animaciones (ronda 3)

- **Instalador:** `Editor-IA-0.19.0-instalador.exe`, 268 MB, SHA-256 `e7e465c492c6b5f23841f3bf49de91f1b6fb2cb63be3bf80d0bddc9c1b83712d`.
  - Prueba en limpio con `test_installer.ps1`, todo OK: 1 003 MB instalados; autoprueba 12/12 en 31 s; ventana, cierre sin procesos y desinstalación conservando los datos.
  - C: +1 MB en la prueba y −20 MB al empaquetar (actividad normal de Windows incluida).
- **Portátil** (`entrega\Editor IA`) a la 0.19.0 con el espejo de siempre, excluyendo por ruta los datos, `config\electron`, `config\caption-styles\user` y las bibliotecas de NVIDIA.
  - Se copiaron 106 archivos (243 MB) y se quitaron 763 archivos viejos del programa (14 MB).
  - Siguen los 25 proyectos, los 11 GB de modelos y las bibliotecas de NVIDIA.
  - Autoprueba 12/12 en 63 s, sin procesos colgados.
- **Novedades:**
  - **Animaciones de entrada, salida y bucle** (R3-1, [ADR-0018](adr/0018-animaciones-de-clip.md)), con 27 presets: 3 de Claude y 24 de Antigravity (A11).
  - **Biblioteca de recursos** con nueve pestañas, tarjetas, búsqueda y arrastre (R3-2).
  - **Vistas previas animadas** de los 60 plugins (A14).
  - **Animaciones de la interfaz** (A13, con correcciones al integrarlas).
  - **Investigación de recursos con licencia abierta** (A12), pendiente de decidir qué se descarga.
- **Pruebas:** pytest 1555/1555, capas, ruff, Vitest 389/389 y tipos.

## 0.18.0 — 2026-11-29 · Plan A–H (etapas 1–8 y 10–13), indicador de recursos y FFmpeg propio

- **Instalador:**
  - `Editor-IA-0.18.0-instalador.exe`, 266 MB, SHA-256 `74c8b8877b6aa7615205ff9574dd47d77e49c8d3ea4bbe381d51dae5716ea8e1`;
  - lleva la compilación propia de FFmpeg (`win64-editoria`) con su licencia, sus avisos y la nota de la fuente;
  - prueba en limpio, todo OK: instalación en 74 s (1 001 MB), autoprueba 12/12 en 55 s, ventana, cierre sin procesos y desinstalación conservando los datos. C: −4 MB.
- **Portátil** (`entrega\Editor IA`) actualizada a la 0.18.0, conservando los datos. Autoprueba 12/12 en 54 s.
- Todo lo de abajo, desde la 0.17.3, va en esta versión.

- **Indicador de recursos y etapas 10–13 del plan A–H (2026-11-29):**
  - **Indicador abajo a la izquierda:** CPU, RAM, VRAM y disco en todas las pantallas, con un borde fino. Un hilo del servicio toma las muestras (CPU y RAM cada 2 s, VRAM con `nvidia-smi` cada 6 s) y `GET /api/system/usage` devuelve la última sin esperar. Sin GPU NVIDIA, la VRAM es «—». Pruebas: `test_resource_monitor.py` (6), `resource_meter.test.ts` (4).
  - **Etapa 13, reparto de recursos:** límites del usuario encima del perfil (`PUT /api/hardware/limits`): tareas pesadas a la vez (1–4), GPU para la IA (sí/no), hilos de CPU para la IA y RAM libre mínima. La cola deja esperando una tarea pesada si ya hay otra en marcha y falta RAM («Esperando memoria libre…»). Con la GPU reservada, Whisper en automático y el modelo de lenguaje van a la CPU, y se prefiere el llama.cpp sin CUDA. Comprobado: el servidor del modelo de lenguaje ya se cerraba tras cada tarea y ya miraba la VRAM libre. **Sin medir:** no se cambia ningún valor por defecto ni se añade el cupo `nvenc` (necesita medir exportar y transcribir a la vez). Pruebas: `test_resource_limits.py` (13), `hardware_limits.test.ts`.
  - **Etapa 11, imágenes y stickers desde un comentario (E1 parte 1 y E2):** adjunto opcional del comentario (`attachment: {kind: image|sticker, media_id|template, position}`, validado y en el esquema). La imagen se importa al proyecto con el flujo normal. Con adjunto, la propuesta pone el gráfico en el tramo del comentario sin pasar por el modelo. Las reglas y el modelo de lenguaje entienden stickers por su nombre, posición y duración; una imagen sin adjunto pide adjuntarla. `GET /api/feedback/stickers`. Pruebas: `test_comment_attachments.py` (20, con exportación real que comprueba la transparencia del PNG), `comment_attachments.test.ts`. **Sin probar:** el diálogo de importación de Electron (se probó en modo navegador y por la API).
  - **Etapa 12, efectos por tramo (G):** operaciones `clip.range_effect` y `clip.range_effect_remove` (un paso de deshacer): cortan el clip y sus vinculados en los bordes y aplican color, volumen o velocidad solo dentro; las piezas llevan la marca `range_effects` (nueva en el esquema) para listar y quitar el efecto restaurando el valor anterior. Los cortes se quedan al quitarlo. Panel «Efectos por tramo» en el inspector. Los comentarios con tramo («más brillo», «baja el volumen», «más rápido») usan esta operación. Pruebas: `test_range_effects.py` (15, con exportación real que mide brillo, −24 dB y la duración a 2× en su tramo), `range_effects.test.ts`.
  - **Etapa 10, tutorial de bienvenida (B1):** 6 pasos; la marca «ya visto» va en los ajustes del servicio (`GET/PUT /api/ui/welcome`); se reabre en «Ayuda». El último paso lista cada herramienta de IA con el modelo que necesita, si está instalado y, si falta, el más pequeño con su tamaño y licencia; no descarga nada. Pruebas: `test_welcome.py` (2), `welcome.test.ts`.
  - **Fuera de este bloque:** etapa 9 (en pausa con la POC 6 de B2), etapa 14 (requiere decidir un modelo de visión) y permisos del instalador (el diagnóstico concluyó que no hace falta pedir ninguno). Detalle en `docs/plan-modulos-A-H/ETAPAS10-13-INFORME.md`.

- **Vista previa independiente de subtítulos (etapa 8 original del plan A–H; F):**
  - **Muestra en Subtítulos → Estilo:** se dibuja con libass a partir del mismo `to_ass` que la exportación y con el lienzo del proyecto. Fondo neutro, texto de muestra editable y un bucle corto para el resaltado y las animaciones. Es independiente del visor principal: tiene su propio trabajador y se libera al cerrarla.
  - **Borrador con «Aplicar» y «Cancelar»:** mientras se prueba, el proyecto, el historial, el visor, la exportación y las preferencias no cambian. «Aplicar» es una sola operación `caption.style`.
  - **Cambio de comportamiento:** antes, cada control cambiaba el proyecto al momento (un paso de historial por cambio). Ahora hay que pulsar «Aplicar». «Guardar este estilo» guarda el borrador y ya no cambia el proyecto por sí solo.
  - **Tiempo real:** los deslizadores y los selectores de color actualizan la muestra mientras se arrastran (propiedad opcional `onLive` en `NumberField` y `ColorField`, sin cambios para el resto del editor).
  - **Cambios externos con un borrador abierto:** se reconcilian campo a campo; si chocan, se avisa y se elige.
  - **Nuevo control:** color de la sombra.
  - **API:** `POST /api/captions/ass-preview` (no modifica el proyecto).
  - **Pruebas nuevas:** `test_style_preview.py` (7) y `style_draft.test.ts`. Detalle en `docs/plan-modulos-A-H/ETAPA8-SUBTITULOS.md`.

- **Gráficos superpuestos y comentarios juntos (etapa 7 original del plan A–H; C3, segunda parte):**
  - **Visor:**
    - **Alt+clic** elige el gráfico de debajo y recorre la pila de arriba abajo; empieza de nuevo al mover el ratón, cambiar de instante o cambiar el proyecto. **Alt+arrastrar** mueve el elegido.
    - **Clic derecho:** «Elementos aquí» (cada gráfico con su nombre y su pista) y «Traer adelante / Enviar atrás», que suben o bajan la pista del gráfico una posición visible, saltando las de audio. Es un solo paso de deshacer y coincide con la exportación.
    - No se reordena una pista bloqueada ni un cambio que separaría una máscara de pista de su clip: se avisa.
  - **Arreglado:** al subir o bajar una pista, el visor mantenía el orden antiguo de los clips que ya estaban cargados hasta recargar o alejarse. La exportación ya salía bien.
  - **Franja de comentarios:** las burbujas que se pisarían a la escala actual se ven como una con el número y una lista para llegar a cada comentario con sus opciones de siempre. Solo cambia el dibujo.
  - **Pruebas nuevas:** `viewer_layers.test.ts` y 6 más en `comment_lane.test.ts`. Detalle en `docs/plan-modulos-A-H/ETAPA7-SUPERPUESTOS.md`.

- **Selección múltiple en la línea de tiempo (etapa 6 original del plan A–H; C2):**
  - **Cambio de comportamiento — Mayús+clic:** antes **añadía** el clip pulsado (y su grupo) a la selección. Ahora **sustituye** la selección por el **rango** entre el último clip elegido y el pulsado. Para añadir un rango: **Ctrl+Mayús+clic**. Ctrl+clic sigue añadiendo o quitando un clip.
  - **Rangos entre pistas:** entran todos los clips de las pistas comprendidas entre las dos que se cruzan con el intervalo de tiempo (los grupos, enteros, como en el recuadro).
  - **Esc** quita la selección (atajo configurable, como antes), pero ya no actúa dentro de la ventana de Tareas ni durante un arrastre en el visor; los diálogos y campos de texto ya se respetaban.
  - **Desplazamiento automático:** junto al borde, la vista avanza sola en horizontal y vertical al dibujar un recuadro, y en horizontal al mover clips. Al recortar, no (queda para otra etapa).
  - **Arreglado:** el recuadro se calculaba con el desplazamiento del momento: si la vista se movía durante el arrastre, el recuadro y lo seleccionado se descolocaban. Ahora el inicio queda fijo en el contenido.
  - **Pruebas nuevas:** `timeline_selection.test.ts`. Detalle en `docs/plan-modulos-A-H/ETAPA6-SELECCION.md`.

- **Notas e ideas (etapa 4 del plan A–H):**
  - **Recuadro:** en «Medio original» es más grande (unas 8 líneas), se redimensiona y recuerda su altura.
  - **Borrador:** lo que escribes (texto y tipo) se guarda solo en este equipo, por proyecto y medio. Sobrevive a cambiar de pestaña o de medio, a recargar y a cerrar, y se borra solo al añadir la nota. Si no se puede guardar, se avisa sin tocar el texto.
  - **Lista:**
    - de este medio o de todo el proyecto, con el tipo y el estado (en la línea de tiempo o sin colocar; pendiente, interpretada, aplicada…);
    - **editar** el texto y el tipo, **borrar** (con confirmación; se puede deshacer) e **ir** al instante;
    - **mover al instante actual** del original: conserva la nota (id, texto, tipo, estado) y se puede deshacer y rehacer. API: `PATCH /api/project/comments/{id}` con `source_time`, validado dentro del medio.
  - **Forma de onda:** las notas se ven como líneas rosas, distintas de los momentos destacados.
  - **Pruebas nuevas:** `test_notes_move.py` (4) y `notes_box.test.ts` (11). Detalle en `docs/plan-modulos-A-H/ETAPA4-NOTAS.md`.

- **Momentos destacados en la interfaz (etapa 3 del plan A–H):**
  - **Configuración:** en «Medio original» se pide de 1 a 80 momentos de 5 s a 5 min (con «Usar como predeterminada») y se elige entre todo el medio o solo ciertos tramos. Los tramos se añaden con la entrada y la salida o con las secciones marcadas, y se pueden editar y quitar. Los errores de los tramos se señalan antes de buscar.
  - **Durante la búsqueda:** se ve el progreso con Cancelar, la ventana de Tareas se abre sola, y Reintentar aparece si falla.
  - **Resultados:** en orden cronológico, con todas las notas y búsquedas anteriores. Los momentos y los tramos se pintan sobre la forma de onda.
  - **Cada momento:** se puede previsualizar (se reproduce de inicio a fin), renombrar, cambiar de duración sin tocar los demás, ajustar a mano con la entrada y la salida, subir y bajar (orden manual, con «Volver a cronológico») y quitar (con confirmación).
  - **Guardar:** marcados o todos como secciones (sin duplicar), o enviar los marcados a la línea de tiempo en el orden mostrado. Son dos pasos en el historial: guardar y añadir.
  - **Arreglado:** reproducir o saltar en «Medio original» redibujaba toda la lista de momentos en cada fotograma; con 71 momentos, un bloqueo de 55 ms por fotograma.
  - **Pruebas nuevas:** `highlights_panel.test.ts` (11). Detalle en `docs/plan-modulos-A-H/ETAPA3-INTERFAZ.md`.

- **Momentos destacados: motor y API (etapa 2 del plan A–H; la interfaz llega en la etapa 3):**
  - Hasta **80 momentos** (antes 50), de **5 s a 5 min** cada uno, con 30 s por defecto guardables (`GET/PUT /api/highlights/settings`).
  - **Tramos de análisis:** solo se analiza dentro de los tramos pedidos. Los solapados se rechazan con su mensaje y los contiguos se unen. Ningún momento sale de su tramo y el suavizado no cruza los huecos.
  - **Sin cortes bruscos ni solapes:** los bordes van a un fin de frase o al segundo más tranquilo, y entre momentos vecinos se fija antes una frontera, así que nunca se pisan. Sin subtítulos, «tranquilo» no es silencio real, y las notas lo dicen.
  - **Editar sin regenerar:** cambiar la duración de uno (recortado hasta el borde del vecino si lo pisaría), su inicio y fin a mano (rechazado si pisa a otro) o su nombre. También quitar uno, ordenar a mano y cambiar la duración de todos.
  - **Guardar como secciones** en el orden mostrado (cronológico o manual), sin duplicar los ya guardados.
  - **Menos memoria:** el audio se lee por trozos de 10 min. Con 2 h de audio, la memoria máxima baja de 822 MB a 142 MB.
  - **Con el modelo de lenguaje:** como mucho 120 candidatos, y de los momentos largos lee principio, mitad y final. Medido con Qwen3-8B en 10 min de material: se pidieron 80 momentos de 5 s y salieron 71 (solo 71 tramos destacan, y las notas lo dicen), sin descartes, en 38 s. Si se pide el modelo y no está listo, la búsqueda se hace igual y lo avisa.
  - **Cambio visible:** la lista de momentos sale en orden cronológico (antes, por puntuación).
  - **Pruebas nuevas:** `test_highlights_motor.py` (24; 7 por la API con FFmpeg real). Detalle en `docs/plan-modulos-A-H/ETAPA2-DESTACADOS.md`.

- **Tareas: seguimiento y reintentar (etapa 1 del plan A–H):**
  - **Ventana flotante de Tareas:** se abre sola, abajo a la derecha, cuando empieza un proceso largo (exportar, transcribir, separar hablantes, momentos destacados, etc.). No cambia el panel lateral ni pierde lo que estuvieras escribiendo, y no toma el foco del teclado. Si todo termina bien, se pliega a los 10 s; si algo falla, se queda abierta. Se puede minimizar, cerrar o pasar al panel lateral. Se desactiva en **Ver → Abrir Tareas al empezar un proceso largo**. Las tareas automáticas (miniaturas, forma de onda, proxy, vista previa renderizada, estimar tamaño) no la abren.
  - **Más información por tarea:** tiempo transcurrido, recursos que reserva (GPU, CPU pesada, disco) y **Detalles** (fechas, duración, mensaje, error técnico) con **Copiar informe**.
  - **Reintentar** una tarea fallida o cancelada, solo de los tipos comprobados uno a uno: exportar, transcribir y reprocesar subtítulos, verificar un modelo, momentos destacados, separar hablantes, buscar caras, estabilizar, detectar escenas e invertir. El reintento vuelve a validar el proyecto, los archivos (por su huella), los modelos y los recursos. Una tarea solo se reintenta una vez. El resto dice «vuelve a lanzarla desde su panel».
  - **Exportar otra vez** usa la instantánea del montaje guardada al pedirla, no los cambios posteriores, y nunca sobrescribe un archivo («Nombre (2).mp4»). Se niega si un medio cambió o falta.
  - **Esquema de tareas:** `job.schema.json` declaraba el recurso `gpu_vram_mb` en vez de `gpu`, que es el que usa la cola; ya está corregido, y añade `retryable`, `retry_of` y `retried_by`.
  - **Pruebas nuevas:** `test_jobs.py` (+7), `test_jobs_retry.py` (5, con FFmpeg real) y `job_info.test.ts` (+9). Detalle en `docs/plan-modulos-A-H/ETAPA1-TAREAS.md`.

- **Etiquetas de color de las exportaciones:**
  - **Problema:** los vídeos exportados declaraban el espacio de color BT.709, pero no los primarios ni la transferencia; ffprobe los daba como «unknown». La imagen era correcta, pero algunos reproductores podían interpretar mal el color.
  - **Causa:** FFmpeg 8 toma esas dos propiedades de los fotogramas y no de las opciones `-color_primaries`/`-color_trc`, y el lienzo de la composición no las llevaba.
  - **Arreglo:** el grafo termina ahora declarando los primarios y la transferencia BT.709, que es como ya se componía. El espacio y el rango los sigue negociando FFmpeg con el codificador, para no falsear grafos que trabajan en rango completo, como la máscara por luminosidad. La imagen no cambia.
  - **Alcance:** vale para todos los perfiles y codificadores, para la conversión HDR (PQ y HLG) a SDR y para el intermedio de los clips compuestos. El GIF no guarda etiquetas de color, y CineForm en MOV no guarda el rango.
  - **Pruebas nuevas:** `test_export_color_tags.py`. Detalle en ETAPA4 §26.

- **Reproducción inversa:** las partes de imagen que se invierten se generan sin pistas de subtítulos (`-sn`). Es una protección explícita para medios que traigan subtítulos propios (p. ej. teletexto o ARIB en un `.ts`); el MP4 de FFmpeg 8.1 no las elige por su cuenta, así que el resultado no cambia. Prueba nueva: invertir un medio con pista de subtítulos conserva imagen y sonido, al revés y sincronizados.

## 0.17.3 — 2026-11-05 · Corregir quién habla, comentarios sobre un tramo y voces con frases elegidas

### Guardar una voz con los subtítulos que tú eliges

- En cada subtítulo seleccionado hay un botón **«Muestra de voz»**. Marca varios en los que hable una misma persona sola y, arriba de la lista, elige de quién es (se propone el hablante que más se repite) y pulsa **«Guardar voz»**. La huella sale de esas frases, que tú sabes que son suyas, en vez de lo que separó el programa. Hace falta al menos 2 s de voz; se usan hasta 8 s de cada subtítulo y 60 s en total. Guardar otra vez a la misma persona afina su huella.
- Se comparó el modelo de voces actual con otros dos (ResNet34-LM y ERes2NetV2): ninguno reconoce mejor en tus videos y uno es 4,5 veces más lento, así que se mantiene el actual (detalle en RENDIMIENTO.md).

### Corregir quién habla, comentarios sobre un tramo y reprocesar subtítulos sin errores

- **Elegir el hablante de un subtítulo:** al seleccionar un subtítulo aparece «Hablante», con los nombres que ya hay, «Sin hablante» y «Otro nombre…». Cambia todas sus palabras, conserva los colores y se deshace con Ctrl+Z. Antes solo se podía cambiar el texto.
- **Los comentarios entienden «está mal etiquetado, es Leonardo»:** proponen cambiar quién habla en ese subtítulo (antes proponían reescribir el texto). El nombre se empareja con el hablante que se le parece («leo» → Leonardo); si no es de nadie, se propone como hablante nuevo y pide confirmación. Si no dice quién es, pregunta. Funciona con las reglas y con el modelo de lenguaje local, que ahora recibe quién habla en ese punto y qué hablantes hay.
- **Comentarios sobre un tramo:** arrastra en la franja «Comentarios» para señalar de qué segundo a qué segundo va el fallo (o escribe la duración en «Dura»). Se dibuja con su duración real y, si pide cambiar el hablante, se aplica a todos los subtítulos del tramo.
- **El texto de un comentario ya no tapa la franja:** se puede hacer clic justo después de un comentario (sobre su texto) para añadir otro.
- **Reprocesar subtítulos:** ya no falla con «Los subtítulos a reprocesar ya no existen» al pedirlo dos veces, se transcriben 3 s de contexto a cada lado (con ~2 s Whisper a menudo no reconocía nada) y se conserva quién habla. Las palabras nuevas se encajan entre los subtítulos vecinos (antes podía salir «Las palabras de los subtítulos deben estar en orden temporal»).

## 0.17.2 — 2026-11-05 · Reconocer voces, seleccionar con un recuadro y arreglos de tus pruebas

### Reconocer voces guardadas y seleccionar con un recuadro en la línea de tiempo

- **Reconocimiento de voces** (Subtítulos → Hablantes): tras separar hablantes y poner un nombre («Hablante 1» → «Ana»), «Guardar voz» guarda la huella de su voz en este equipo, para todos los proyectos. Al separar hablantes de otro video, quien suene claramente a una voz guardada sale ya con su nombre y la marca «voz reconocida»; después «Etiquetar los subtítulos» pone ese nombre en sus subtítulos. Guardar otra vez a la misma persona afina su huella. Las voces se ven y se borran en «Voces guardadas». Usa el mismo modelo de separar hablantes: no se descarga nada.
- **Seleccionar con un recuadro:** en la línea de tiempo, mantén el clic izquierdo en un hueco vacío de una pista y arrastra: se seleccionan los clips (video, audio, títulos…) que toque el recuadro. Con Ctrl o Mayús se añaden a lo ya seleccionado.

### El audio separado se quedaba atrás al retirar clips

- Con el audio de un clip separado («Separar el audio»), retirar un clip anterior con «Eliminar y cerrar hueco» adelantaba el video pero dejaba su audio en su sitio: el video quedaba sin sonido y el audio sonaba más tarde, descuadrado. Ahora el audio vinculado se mueve con su video, también al congelar un fotograma o cambiar la velocidad con cierre de hueco. Si al moverse chocara con otro clip de su pista, la app lo dice y no cambia nada.

### Número de hablantes elegido e interfaz vieja tras actualizar

- **Separar hablantes:** el número de personas elegido ya no vuelve a «Que lo decida el programa» al cambiar de pestaña o de biblioteca, mientras separa se ve el número que lleva la tarea y cada análisis dice lo que se pidió («pediste 3 personas» o «lo decidió el programa»). El número elegido sí se usaba al separar: lo que fallaba era el selector.
- La página de la interfaz ya no se reutiliza desde la caché: tras actualizar la app no puede cargarse la interfaz de la versión anterior.

### Editar proyectos largos ya no tarda segundos

- Con un video de 2 h 44 min con subtítulos, **quitar una sección tardaba unos 11 s** (y como seguía en pantalla, se volvía a pulsar y salía «Esa sección no existe»). Ahora desaparece en ~0,6 s. Lo mismo para cualquier edición en un proyecto así: cada cambio validaba y copiaba el proyecto entero (1,7 MB de subtítulos); ahora solo lo que cambia.
- La franja de subtítulos de la línea de tiempo solo dibuja los del tramo visible.

## 0.17.1 — 2026-11-04 · Arreglos: cola de tareas, base de ajustes y autoprueba

### La autoprueba ya no vacía el registro de fallos

- La autoprueba de la app (`Editor IA.exe --vedit-selftest`) borraba el registro de fallos entero al terminar; ahora quita solo la entrada de prueba que escribe ella misma.

### Errores «bad parameter or other API misuse» con varias consultas a la vez

- La base de ajustes (`database\app.db`) se usaba desde varios hilos a la vez sin protección: con la interfaz consultando las copias automáticas mientras otra parte de la app leía o guardaba un ajuste, salían errores «InterfaceError: bad parameter or other API misuse» y algún ajuste podía no guardarse. Ahora cada consulta espera su turno.

### La app ya no retoma sola exportaciones que quedaron en cola

- Al abrir la app, lo que había quedado esperando en la cola de **Tareas** (exportaciones, vistas previas, tareas de IA) ya no se pone a trabajar solo: aparece como cancelado, con el motivo, y se vuelve a pedir si aún hace falta. Las miniaturas, las formas de onda, los proxys y las descargas de modelos sí continúan. Antes, una vista previa de comentarios de la 0.16.0 que se quedó en cola se puso a exportar 2 h 44 min por CPU al abrir la 0.17.0.

## 0.17.0 — 2026-11-04 · Equipos básicos: perfil del equipo, instalador sin NVIDIA, IA de texto por CPU y línea de tiempo ágil

- **Exportar con Intel Quick Sync y AMD AMF** (H.264 y H.265). Al arrancar se prueba una codificación real con los mismos ajustes de calidad que la exportación; solo aparecen en «Codificador» si funcionan en ese equipo. Si fallan al exportar, se repite sola por CPU y el informe lo dice, igual que con NVENC.
- **Perfil del equipo** (Diagnóstico → Sistema y capacidades → «Este equipo»): se detecta el procesador, los hilos, AVX2, la RAM, las gráficas y el disco (aportación de Antigravity, A7) y se clasifica en básico, medio o alto; se puede fijar a mano. En un equipo **básico**: una tarea pesada a la vez, proxys de 360p y modelos de IA ligeros por defecto (Whisper small y el modelo de texto más pequeño instalado). Medio y alto quedan como siempre.
- **Instalador más pequeño:** 305 MB en vez de 1344 MB, y 1,1 GB instalado en vez de 3,1 GB, porque ya no lleva las bibliotecas de NVIDIA. Si tienes una tarjeta NVIDIA, «Modelos de IA» te ofrece «Bibliotecas de NVIDIA para la GPU» (1,37 GB, licencia de NVIDIA) para transcribir por GPU; sin ellas se transcribe por CPU y la app lo dice. Los modelos de lenguaje no cambian (su runtime ya trae sus DLL).
- **Línea de tiempo mucho más ágil con proyectos largos** (con la auditoría A9 de Antigravity): con 1000 clips, arrastrar un clip pasa de unos 315 ms por fotograma a 10 ms, y cambiar el zoom de 1,1 s a 30 ms. Solo se dibujan los clips y las marcas de la regla del tramo visible.
- **Vista previa más ligera con color y efectos:** cada fotograma se sube a la gráfica una sola vez, no en cada tick del reloj del visor (con un video de 30 fps, la mitad de trabajo: de 233 a 107 MB/s).
- **Miniaturas de los clips sin deformar:** antes se estiraba la tira del medio entero (con un medio de 2 h, cada miniatura medía 28 800 px); ahora cada tramo del clip muestra su miniatura una vez, con su proporción.
- **Aviso en el visor** cuando lo que se ve u oye en ese punto es aproximado: efectos que solo se ven al exportar o aproximados, máscara de pista, estabilizado y procesado de sonido (filtros, ruido, compresor, voz).
- **IA de texto sin tarjeta NVIDIA:** en «Modelos de IA» hay un motor nuevo, «llama.cpp … CPU y Vulkan, sin CUDA» (31 MB, MIT), y un modelo pequeño, **Qwen3 1.7B** (1,1 GB, Apache-2.0). Sin NVIDIA, o en un equipo básico, se usan por defecto: comentarios, traducción, títulos y versiones funcionan por CPU a unos 10 tokens/s con ~2,2 GB de RAM. Sin AVX2 la IA de texto por CPU no se intenta y se explica por qué.
- Banco del equipo básico simulado (A8) en `RENDIMIENTO.md` e investigación de motores y modelos ligeros (A10) en `docs/revisiones/`.

### También en la 0.17.0 (2026-11-03) · Mover en el visor, colores por hablante y avance de comentarios

- **Mover subtítulos y gráficos en el visor:** clic y arrastrar. Se guarda en un paso deshacible y se exporta igual.
- **Hablantes:** cada uno con su color de texto (en el visor y en el video), que se puede cambiar. Opcionalmente, su nombre delante («Ana: …»), también en SRT; en VTT, como etiqueta de voz.
- **Comentarios:** barra de avance, a qué tarea espera si está en cola, y confirmación al aplicar con «Ir al cambio». La vista previa solo exporta los segundos del comentario y ya no espera a otras tareas pesadas.
- **Aviso al cerrar** la app de escritorio: «¿Estás seguro de que deseas cerrar sin guardar?» con «Guardar y salir» (guarda además una copia de seguridad del proyecto), «Estoy seguro» y «Cancelar». Avisa también si hay tareas en marcha.
- **Arreglo:** una palabra muy larga inventada por la transcripción ensanchaba el panel de Subtítulos y escondía el texto del botón «Transcribir».

## 0.16.0 — 2026-11-03 · Clips compuestos y recursos de Antigravity

Instalador `Editor-IA-0.16.0-instalador.exe` (1 344 MB) con todo lo de las entradas siguientes desde la 0.15.0: atajos configurables, biblioteca organizada, diseños de la interfaz, vista previa renderizada, máscara de pista, Fases 14 y 16, curva Bézier, clips compuestos, arreglo del menú del clic derecho, recursos A1–A6 y renombrar versiones.

**Proyectos: formato v4.** Al abrir un proyecto anterior se migra, guardando antes una copia. Un proyecto abierto con la 0.16.0 ya no se abre con la 0.15.0 ni anteriores.

## Sin versión — 2026-11-03 · Recursos de Antigravity (A1–A6) y renombrar versiones

- **Pluma:** las escenas admiten trazados libres (`path`) con rectas y curvas, abiertos o cerrados, con relleno y contorno, y con animación de trazado.
- **6 presets de animación de texto:** entrada deslizada, rebote elástico, máquina de escribir, cascada por palabras, caja cinética y arco ondulante.
- **8 stickers originales:** flecha indicadora, marco luminoso, destello estelar, bocadillo, etiquetas «Nuevo» y «Oferta», visor REC y sello verificado.
- **Vista previa más fiel** de viñeta, corrección de lente, color selectivo, temperatura y de las transiciones de círculo y disolución: ahora sigue las fórmulas de la exportación.
- **Renombrar una versión** se hace en la propia tarjeta (Intro guarda, Esc cancela). Antes usaba una ventana que la app de escritorio no admite.

## Sin versión — 2026-11-03 · Arreglo: el menú del clic derecho actuaba sobre otro clip

- Con un clip seleccionado, el clic derecho sobre **otro** y «Eliminar», «Cortar», «Dividir»… actuaban sobre el que ya estaba seleccionado. Ahora actúan sobre el clip del clic (y su grupo).

## Sin versión — 2026-11-03 · Clips compuestos (secuencias anidadas, Fase 11)

- **Crear un clip compuesto:** elige clips, clic derecho → «Crear clip compuesto». Pasan a un clip único en la pista de vídeo más alta de la selección, en el mismo tramo, con su audio vinculado.
- **Lo que hagas al compuesto afecta al conjunto:** posición, escala, giro, opacidad, fundidos, modo de fusión, color, efectos, velocidad y transiciones.
- **Editar lo de dentro:** doble clic (o «Abrir» en el inspector). La barra «Montaje principal › …» sobre la línea de tiempo vuelve atrás. Se pueden anidar hasta 4 niveles, y las copias de un compuesto comparten su contenido.
- **Deshacer el compuesto** (menú o inspector) devuelve los clips a su sitio, recortados a lo que mostraba. Si el compuesto tiene ajustes propios, primero hay que quitarlos.
- **Exportar:** cada compuesto se renderiza antes, sin pérdida, y se guarda en la caché. La primera vez tarda más; después, si no cambió, menos.
- **Visor:** muestra los compuestos desplegados. Con color, efectos, fundidos o keyframes del compuesto, o con clips que se salen del cuadro, avisa de que la vista es aproximada («Renderizar» la muestra tal cual).
- El formato del proyecto pasa a la **versión 4**. Al abrir un proyecto antiguo se migra con una copia previa, y los proyectos v4 no se abren en instaladores anteriores.

## Sin versión — 2026-11-02 · Curva Bézier editable en los keyframes (Fase 14)

- **Keyframes → Suavizado → «Personalizada (Bézier)»:** cada tramo puede tener su propia curva: arrastra los dos puntos de control, escribe sus valores o elige un preset (Suave, Entrada, Salida, Rebote, Anticipación). Admite pasarse del valor final y volver (rebote).
- Se ve igual al reproducir y al exportar (en la exportación, con 24 tramos lineales: diferencia de menos del 1 %).

## Sin versión — 2026-11-02 · Revisión de los aportes de Antigravity (Fases 14 y 16)

- **Corregido: la pantalla dividida desincronizaba el sonido.** Al alinear los clips en el tiempo movía el vídeo pero no su audio vinculado (separado o sincronizado), y el vínculo se perdía. Ahora lo vinculado se mueve igual; si no cabe, avisa. Tampoco rompe en silencio un grupo con clips no elegidos: pide desagrupar antes.
- **Corregido: «Limpiar caché» podía borrar archivos en uso.** Ya no limpia mientras haya tareas en marcha (exportaciones, renders, derivados) y la ventana Sistema muestra el motivo.
- La curva «Bézier suave» se llama ahora «Muy suave (S quíntica)»: es una curva fija, no un editor de curvas Bézier (sigue pendiente).
- El efecto «Temperatura Kelvin» se comprueba como los demás contra las capacidades de FFmpeg (`colortemperature`).

## Sin versión — 2026-11-01 · Optimización, caché, VRAM y resiliencia (Fase 16)

- **Sistema → «Caché y almacenamiento temporal»:** desglose de espacio y número de archivos en medios derivados, segmentos de render, vistas previas y escenas gráficas, con botón «Limpiar caché» que conserva los derivados del proyecto abierto.
- **Sistema → «Presupuesto de VRAM por modelo IA»:** evaluación en vivo de cada modelo frente a la VRAM libre de la GPU (dejando 768 MB de reserva para el sistema y el visor WebGL), indicando si cabe en GPU o pasa a CPU.
- **Validación de proyectos largos y resiliencia:** pruebas automáticas con montajes de 300 clips, memoria RSS acotada, medios dañados y recuperación de trabajos interrumpidos en SQLite.
- **Servidor:** `GET /api/system/cache`, `POST /api/system/cache/evict` y `GET /api/system/vram`.

## Sin versión — 2026-11-01 · Recursos creativos originales (Fase 14)

- **Keyframes → curvas cúbicas y suave:** nuevos suavizados `Entrada cúbica`, `Salida cúbica`, `Cúbica (S)` y `Muy suave (S quíntica)` (curva fija; el editor de curvas Bézier sigue pendiente) con la misma fórmula en la vista previa y en las expresiones de exportación de FFmpeg, más minigráfico SVG de la curva en el inspector.
- **Gráficos → Texto curvo y nuevas plantillas:** propiedad `curve` ($-100\,\%$ a $+100\,\%$, fija o animada con keyframes) para trazar textos sobre un arco circular; control deslizante de curvatura al editar textos a mano; nuevas plantillas integradas «Título curvo» (`builtin.graphics.curved-title`) e «Insignia animada» (`builtin.graphics.badge`).
- **Efectos y transiciones integrados:** nuevos efectos declarativos con shader GLSL (`Viñeta`, `Corrección de lente`, `Color aislado`, `Temperatura Kelvin`) y nuevas transiciones (`Círculo que abre`, `Círculo que cierra`, `Disolución granulada`).
- **Inspector → «Pantalla dividida»:** al seleccionar de 2 a 4 clips visuales, diseños en un clic (`Lado a lado (2)`, `Arriba y abajo (2)`, `3 paneles`, `Cuadrícula 2×2` y `Restablecer encuadre`) mediante la operación reversible `clip.split_screen`.

## Sin versión — 2026-10-31 · Máscara de pista (Fase 11)

- **Propiedades → Imagen → «Máscara de pista»:** el clip solo se ve donde hay algo en la pista de encima (por su alfa) o según lo claro que sea (por su luminosidad); «Invertir» lo da la vuelta. La pista de encima hace de máscara y no se dibuja. Se mantiene la opacidad del clip.
- Se ve al exportar y con «Renderizar» bajo el visor; en la línea de tiempo el clip lleva la insignia «Máscara».

## Sin versión — 2026-10-31 · Vista previa renderizada (Fase 11)

- **Visor → «Renderizar»:** lo seleccionado, 10 s desde el cabezal o todo el montaje, a 540p con el mismo proceso que la exportación. Se abre en la pestaña «Renderizado»: ahí se ve y se oye todo, también el mosaico de caras, los efectos de voz y los filtros de audio que el visor no aplica.
- Si no cambió nada se reutiliza al momento; si el montaje cambia, la pestaña lo avisa (y deja de avisar si lo deshaces).
- **Servidor:** `POST /api/project/preview-render` (con `check_only` para comprobar si sigue al día) y `GET /api/preview-render/{clave}.mp4`.

## Sin versión — 2026-10-31 · Diseños de la interfaz (Fase 11)

- **Ver → «Diseños de la interfaz…»:** Predeterminado, Edición (línea de tiempo alta), Visor grande (sin zonas laterales), Color, Audio y Subtítulos; y los tuyos: «Guardar el actual» con un nombre (hasta 10), «Usar» y «Borrar».
- **Ver → «Bibliotecas» / «Inspector»:** muestran u ocultan cada zona lateral; se recuerda entre sesiones.

## Sin versión — 2026-10-31 · Biblioteca organizada (Fase 11)

- **Medios:** buscador (nombre, carpeta o etiqueta, sin importar tildes), pestañas «Todos», «Favoritos», «Sin carpeta» y una por carpeta con su número de medios.
- **Carpetas:** el botón de carpeta nueva; arrastra un medio a una carpeta para moverlo; «Renombrar carpeta» y «Borrar carpeta» (sus medios se quedan). Los archivos no se mueven: es solo organización del proyecto.
- **Favoritos y etiquetas:** la estrella de cada medio; debajo de la lista, la carpeta y las etiquetas del medio elegido. Todo se deshace con Ctrl+Z.
- **Formato:** campos `folder`, `tags` y `favorite` en los medios y `media_folders` en el proyecto. Operaciones `media.organize` y `media.folder.add/rename/delete`.

## Sin versión — 2026-10-31 · Atajos de teclado configurables (Fase 11)

- **Ayuda → «Atajos de teclado…»:** cada acción del montaje con sus teclas; «Añadir» y pulsa la combinación, × para quitarla, «De fábrica» o «Restablecer todos». Si la tecla ya era de otra acción, pasa a la nueva y se avisa. Buscador por acción o por tecla.
- Los menús y la barra de iconos de la línea de tiempo muestran las teclas que estés usando. Se guardan en la carpeta de datos (`shortcuts.json`), solo los cambios.
- **Servidor:** `GET`/`PUT /api/shortcuts`.

## Sin versión — 2026-10-31 · Modos de fusión (Fase 11)

- **Propiedades → Imagen → «Fusión»:** multiplicar, trama, superponer, oscurecer, aclarar, diferencia, añadir, luz fuerte, sobreexponer color y subexponer color. Se ve igual en la vista previa y al exportar.
- «Pegar atributos → Opacidad y fusión» copia también el modo.

## Sin versión — 2026-10-31 · Multicámara (Fase 12)

- **Inspector → Vídeo → «Multicámara»:** con el clip de la cámara principal seleccionado, marca los vídeos de las otras cámaras y «Crear multicámara». Se sincronizan por el sonido y el sonido de la cámara principal pasa a su propia pista.
- **Cambiar de cámara:** la cuadrícula muestra todas las cámaras en el instante del cabezal; pulsa una (o las teclas 1–9), también mientras reproduces. Cada cambio corta el clip; si esa cámara deja de grabar antes, se usa hasta donde grabó. Los clips llevan la insignia «Cám N».
- Sin secuencias anidadas: los trozos son clips normales (se recortan, se mueven y se vuelven a cambiar de cámara).
- **Servidor:** `POST /api/multicam`; operaciones `clip.multicam` y `clip.switch_angle`. En la caja de herramientas, «Edición multicámara» pasa a funcional.

## Sin versión — 2026-10-31 · Ritmo y sincronizar audio externo (Fase 12)

- **Audio → «Ritmo»:** detecta el tempo de la música del clip y pone un marcador morado «Ritmo» en cada tiempo (o cada 2, 4 u 8). Repetirlo sustituye los anteriores; «Quitar los marcadores de ritmo» los borra sin tocar los tuyos.
- **La línea de tiempo se pega a los marcadores** al mover y recortar clips y al llevar el cabezal (antes solo a los clips y al cabezal).
- **Audio → «Sincronizar audio externo»** (en un clip de vídeo): elige la grabación de audio de la biblioteca y se coloca alineada con el sonido de la cámara (precisión de menos de 1 ms), vinculada al clip y, si quieres, con la cámara en silencio. Avisa si no encuentra dónde coinciden.
- `clip.add` admite `link_with` (vincular el clip nuevo con otro en el mismo paso).
- **Servidor:** `POST /api/audio/beats`, `/api/audio/beats/clear` y `/api/audio/sync`. En la caja de herramientas, «Sincronización de ritmo» pasa a parcial.

## Sin versión — 2026-10-31 · Efectos de voz y mezclador (Fase 12)

- **Audio → «Efecto de voz»:** voz grave, voz aguda, ardilla, monstruo, robot, teléfono, radio antigua y eco. El tono cambia sin cambiar la duración ni la sincronía con la imagen. Se oye al exportar y en «Comparar».
- **Audio → «Mezclador»:** una tira por pista con sonido, con medidor de nivel en vivo, volumen, panorámica, silencio (M) y solo (S), y el medidor general. La panorámica de pista es nueva y se aplica igual al reproducir y al exportar.
- En la caja de herramientas: «Cambiador de voz» y «Mezclador y ecualizador».
- **Servidor:** `GET /api/audio/voice-fx`; `track.update` admite `pan`. El formato del proyecto admite `pan` en las pistas.

## Sin versión — 2026-10-30 · Panorámica y ecualizador paramétrico (Fase 12)

- **Propiedades → Audio → «Panorámica»:** de −100 % (izquierda) a 100 % (derecha), con potencia constante: el canal contrario se mezcla en el lado elegido.
- **Audio → «Ecualizador paramétrico»:** hasta 6 bandas (campana, estante de graves, estante de agudos) con frecuencia, ganancia y anchura; se arrastran sobre la curva.
- Los dos **se oyen ya al reproducir** en el editor, no solo al exportar: el editor (Web Audio) y la exportación (FFmpeg) usan las mismas fórmulas y la curva dibujada es la real.
- El ecualizador de 3 bandas sigue como estaba. Ambos se copian con «Pegar atributos → Audio» y pasan al clip de audio al separarlo.

## Sin versión — 2026-10-30 · Igualar color (Fase 12)

- **Color → «Igualar con otro clip»:** elige un clip de referencia del montaje y pulsa «Igualar». Lleva el brillo, el contraste y el tono de cada canal de los clips seleccionados a los de la referencia, midiendo varios fotogramas de cada uno, con las ruedas de sombras y luces. El resto del color se conserva y se deshace en un paso.
- Si las imágenes son muy distintas y las ruedas no alcanzan, lo avisa.
- **Servidor:** `POST /api/color/match`. En la caja de herramientas, «Paleta de colores con IA» incluye ahora igualar con un clip.

## Sin versión — 2026-10-30 · Monitores de color (Fase 12)

- **Color → «Monitores»:** histograma RGB y de luminancia, forma de onda de luminancia y vectorscopio con las marcas de los colores al 75 %. Miden el fotograma del cabezal **tal como se exporta** (color, efectos y gráficos), no la vista previa, y avisan si hay negros o blancos recortados.
- Se miden al pulsar y otra vez cada vez que se confirma un cambio de color.
- **Servidor:** `POST /api/color/scopes`.

## Sin versión — 2026-10-30 · Ruedas de color y HSL (Fase 12)

- **Color → «Ruedas de color»:** sombras, medios y luces. El punto añade un tono (más lejos del centro, más fuerte) y el deslizador de debajo sube o baja el brillo de esa zona. Con el ratón, con las flechas (Mayús: pasos grandes) y doble clic para centrar.
- **Color → «HSL por color»:** matiz, saturación y luminosidad de 8 franjas (rojo, naranja, amarillo, verde, cian, azul, morado y magenta). Las franjas vecinas se reparten el tono sin saltos y los grises no cambian.
- Todo entra en la misma tabla 3D que ya usaban la vista previa y la exportación, así que se ve igual en las dos.
- Corregido: la vista previa no pedía la tabla de color de un clip que solo tuviera ruedas o HSL.

## Sin versión — 2026-10-30 · Traducir subtítulos

- **Subtítulos → Texto → «Traducir»** con el modelo de lenguaje local (Qwen3-8B, ya instalado): inglés, español, francés, portugués, italiano o alemán. Cada subtítulo traducido ocupa el tiempo del original.
- Con el resultado: **«Guardar SRT/VTT»** (archivo «Nombre (en).srt» en la carpeta de exportación, sin tocar el proyecto) o **«Usar en el montaje»** (sustituye los subtítulos en un paso; Ctrl+Z vuelve al original).
- Lo que el modelo devuelve vacío o desproporcionado se queda en el idioma original y se cuenta.
- **Servidor:** `POST /api/captions/translate`, `…/{trabajo}/export` y `…/{trabajo}/use`. En la caja de herramientas, «Traducción con IA» pasa de «en desarrollo» a funcional.

## Sin versión — 2026-10-30 · Mosaico de caras

- **Inspector → Vídeo → «Caras: reencuadre y mosaico»:** tras «Buscar caras en el clip» (YuNet, ya instalado), «Pixelar las caras elegidas» pone un mosaico sobre las personas marcadas que **las sigue cuando se mueven**, solo mientras se ven. «Quitar mosaico» lo quita; también se deshace con Ctrl+Z.
- Las cajas se guardan en tiempo del medio: recortar o dividir el clip después no las descoloca. Un clip con mosaico no admite transición (en ella se verían las caras).
- Se ve al exportar y en «Fotograma», no en la vista previa.
- **Servidor:** `POST /api/vision/faces/{id}/mosaic`. En la caja de herramientas, «Mosaico facial con IA» pasa a funcional.

## Sin versión — 2026-10-30 · Reducir ruido del vídeo

- **Efecto nuevo «Reducir ruido»** (FFmpeg `hqdn3d`, sin IA): quita el grano de los vídeos con poca luz comparando cada fotograma con los de al lado. Dos ajustes: dentro de cada fotograma (6) y entre fotogramas (12; más alto limpia más, pero deja estela en lo que se mueve). Como «Quitar parpadeo», solo se ve al exportar.
- Medido con ruido moderado: −55 % de ruido entre fotogramas, sin emborronar la imagen.

## Sin versión — 2026-10-30 · Edición por transcripción

- **Subtítulos → «Cortar por texto»:** la transcripción del montaje como texto corrido. Clic en una palabra lleva el cabezal a ella, Mayús+clic elige hasta ahí y Supr (o «Cortar») quita ese tramo del montaje en todas las pistas, cerrando el hueco. Ctrl+Z lo deshace en un paso. La palabra que suena se subraya.
- El tramo va del inicio de la primera palabra al comienzo de la siguiente, con como mucho medio segundo de la pausa de detrás.
- **Servidor:** `POST /api/project/transcript/cut` (palabras elegidas → `timeline.remove_ranges`). ADR-0014.
- En la caja de herramientas, «Edición basada en texto» pasa de parcial a funcional.

## Sin versión — 2026-10-30 · Exportación E5: rendimiento medido

- Nuevo `scripts\bench_export_e5.py`: mide cada codificador con un vídeo real (tiempo con verificación, RAM pico de FFmpeg, núcleos de CPU, GPU y VRAM, tamaño y estimación frente al real), 3 repeticiones.
- Resultados en `docs\RENDIMIENTO.md`: con una grabación de juego a 1080p60, H.264 por CPU a 0,68× tiempo real, por GPU a 2,03× (archivos del doble a igual calidad), H.265 por GPU a 1,88× con el tamaño de x264, VP9 a 0,20×, DNxHR 5 veces más rápido que ProRes. La estimación de tamaño acertó a ≤ 4,4 %. Sin cambios en el programa: las mejoras quedan como propuestas.

## Sin versión — 2026-10-30 · Exportación E4: audio, intermedios y transparencia

- **Audio:** frecuencia (la del proyecto, 44 100 o 48 000 Hz), mono o estéreo, y tasa del audio (64 a 320 kb/s) en los formatos con pérdida (AAC, MP3, Opus); WAV y FLAC no la usan. WebM solo admite 48 000 Hz y la ventana no ofrece 44 100.
- **Intermedios para seguir editando, en MOV:** ProRes 422 (LT, normal o HQ según la calidad), DNxHR (LB, SQ o HQ) y CineForm, en 4:2:2. No usan tasa fija; la ventana avisa de que pesan mucho. Se prueban al arrancar como el resto.
- **Fondo transparente** con ProRes 4444 (MOV) o VP9 (WebM): lo que no cubre ningún clip queda transparente. La verificación comprueba que el archivo lleva alfa.
- El informe dice «con transparencia» y, para los intermedios, que el navegador no los reproduce (en vez de un reproductor negro).
- Los perfiles propios guardan también la frecuencia, los canales, la tasa del audio y la transparencia.

## Sin versión — 2026-10-30 · Exportación E3: ventana por secciones y perfiles propios

- **La ventana de exportación va por secciones:** Qué exportar · Formato · Vídeo · Audio · Subtítulos y capítulos · Destino · Avanzado · Resumen. Cada sección aparece solo si el formato la usa (con MP3 no hay «Vídeo»; con GIF no hay «Audio»), y el resumen dice en una línea lo que saldrá («MP4 · H.264 (CPU) · 1920×1080 · 60 fps · calidad alta · 1 min 0 s»).
- **«Guardar como perfil…»:** guarda el formato, el códec, el tamaño, los fps, la calidad, la tasa de bits y la sonoridad con un nombre; aparece en «Mis perfiles» y se puede borrar. No guarda el tramo, la carpeta ni los subtítulos. Los perfiles de fábrica no se pueden pisar ni borrar. Se guardan en `export-profiles\` de la carpeta de datos.
- Al elegir un perfil se aplican su formato, su tasa de bits y su sonoridad, además del códec, la calidad y el encuadre.
- **Servidor:** `POST /api/export/profiles` y `DELETE /api/export/profiles/{id}`; el esquema del perfil admite cualquier formato de la matriz, VP9 y GIF.

## Sin versión — 2026-10-29 · Exportación E2: matriz de formatos, prueba de codificadores y vuelta a la CPU

- **Matriz de formatos** (`render/profiles.py`): cada formato declara sus códecs de vídeo, su audio, si admite pista de subtítulos y si guarda capítulos. La ventana se dibuja con ella y los ajustes se validan con ella: WebM con H.264, GIF con NVENC o MP4 con VP9 se rechazan con un mensaje claro. El codificador del perfil se cambia por el del formato (un MP3 ya no reserva la GPU).
- **Cada codificador se prueba codificando de verdad al arrancar**, no solo NVENC: H.264, H.265, VP9, GIF, AAC, Opus, PCM, FLAC y MP3 (0,67 s en total). Un formato cuyo códec no funciona aparece «no funciona en este equipo», con el motivo, y no se puede elegir.
- **Si la GPU (NVENC) falla al codificar, la exportación se repite sola por CPU** (H.264 → libx264, H.265 → libx265) y el informe lo dice, con la causa. Si se canceló, o el fallo no es de FFmpeg, no se repite.
- Los errores de FFmpeg dan la línea que explica la causa, no la última.

## Sin versión — 2026-10-29 · Exportación E1: tramo, carpeta, tamaño y fps propios, estimación

- **Exportar un tramo:** entrada y salida (HH:MM:SS:FF, con «Cabezal») o el tramo de los clips seleccionados.
  - Se compone solo lo que hace falta: a un clip que empieza mucho antes se le quita el principio, con 2 s de margen. Si un fundido o una transición de entrada aún no han terminado, se conserva entero. El margen se descarta en el propio grafo.
  - El resultado es el de la exportación completa en ese intervalo, con sus capítulos y subtítulos.
- **Carpeta de destino** elegida y recordada. Se comprueba que exista y que se pueda escribir antes de encolar. El archivo se reproduce desde ella en la ventana.
- **Resolución y fps propios** sin crear un perfil. Se rechazan dimensiones impares o fuera de 16–7680 px, fps fuera de 1–120 y H.264 por NVENC por encima de 4096 px.
- **Tamaño estimado antes de exportar:**
  - con tasa fija, se calcula;
  - con calidad constante, GIF o FLAC, «Calcular» mide tres muestras reales de 2 s y da el valor con su margen.
- **Servidor:**
  - `POST /api/project/export` (y por lotes) acepta `width`, `height`, `fps`, `range` y `folder`;
  - nuevo `POST /api/project/export/estimate`, con trabajo `render.estimate` si hay que medir;
  - el informe incluye `range`.
- **Fallo corregido:** con una carpeta sin permiso de escritura, `tempfile.mkstemp` reintentaba sin fin en Windows y habría colgado el servicio.

## Sin versión — 2026-10-29 · Prueba de diagnóstico estable

- **Arreglado el fallo intermitente de `test_the_selftest_finds_a_missing_file_and_a_cut_recording_and_says_why`** (`PermissionError` [WinError 32] al borrar `desaparece.mp4`, en 3 de 4 baterías completas).
  - **Causa:** importar un medio encola sus miniaturas y su forma de onda, que leen el original con FFmpeg. La prueba borraba el archivo en el mismo instante, con esas tareas aún abiertas, y Windows no deja borrar un archivo abierto. Reproducido aparte: 5 de 6 borrados inmediatos fallaron con las tareas en marcha.
  - **Corrección (solo en la prueba):** espera a que terminen las tareas de la cola antes de borrar el archivo, como pasaría de verdad.
  - **El programa no tenía fallo:** cada FFmpeg de esas tareas está registrado en su trabajo, termina al acabar y se mata al cancelar o cerrar. Lo único que nota el usuario es lo normal de Windows: si borra un original justo mientras se generan sus miniaturas, el sistema dirá que está en uso durante unos segundos.

## Sin versión — 2026-10-29 · Pantalla de inicio y caja de herramientas

- **Navegación Inicio · Herramientas · Editor** en la barra superior.
  - El editor sigue abierto por detrás mientras visitas las otras pantallas: al volver conserva la biblioteca, el inspector, la selección y el zoom.
  - Fuera del editor, sus atajos de teclado no actúan (pulsar Supr o M en el inicio no toca la línea de tiempo) y la reproducción se pausa.
- **Pantalla de inicio nueva:**
  - **Relación de aspecto:** 16:9 y 9:16 a mano, y «Más» con 1:1, 4:3, 4:5, 21:9, 3:4 y personalizada. El marco de la tarjeta «Nuevo proyecto» toma esa forma.
  - **Diálogo de nuevo proyecto:** nombre, proporción, resolución (tres tamaños por proporción o a mano, pares, de 16 a 7680) y fps.
    - El proyecto **se crea ya con esos ajustes**, y el primer vídeo que añadas **ya no los cambia**.
    - Cancelar no crea nada.
  - **«Continuar»:** el proyecto abierto o el último abierto, con datos reales.
  - **Accesos rápidos:** las 12 herramientas de la referencia, con su estado, y «Todas las herramientas».
  - **Proyectos locales:** los de la carpeta `projects\` y los recientes de fuera.
    - Cada tarjeta muestra la miniatura (primer fotograma de su primer clip), la resolución, la proporción, los fps, la duración, la fecha de modificación y su estado: abierto, faltan medios, no se puede leer o no encontrado.
    - Búsqueda (sin tildes), orden (modificación, apertura, nombre, duración), cuadrícula o lista (se recuerda) y actualizar.
    - Por proyecto: abrir, mostrar en la carpeta, copiar la ruta y quitar de recientes. **No se borra ningún proyecto desde el inicio.**
- **Caja de herramientas:** 36 herramientas generadas desde un único catálogo (`modules/toolbox/catalog.ts`).
  - Son las 24 de la referencia más 12 que el editor ya tenía, como subtítulos automáticos, limpieza de voz, hablantes o versiones.
  - Búsqueda por nombre y descripción, filtros por categoría (10), IA y estado, orden alfabético y favoritas.
  - **Estados reales:** 16 funcionales, 6 parciales, 1 en desarrollo, 8 requieren modelo y 5 no disponibles. Ninguna se marca como «funcional» sin citar sus pruebas, y una prueba comprueba que existen.
  - Cada tarjeta lleva a su sitio del editor (inspector, biblioteca, panel, medio original o exportación). Si hace falta un clip, un aviso dice dónde está la herramienta. Las que no están hechas abren una ficha con qué hay hoy, qué falta, el modelo que falta en este equipo y la alternativa que existe.
  - **Sin proyecto abierto**, la ficha pide crear o abrir uno, y la herramienta se abre sola al entrar.
- **Aviso al cerrar o cambiar de proyecto:** solo si hay trabajos en curso que se cancelarían (exportaciones, transcripciones, análisis), con sus nombres. Los cambios no se pierden: ya estaban guardados.
- **Acento turquesa en toda la aplicación,** con texto oscuro encima (contraste 7,5:1 frente al 2:1 que daría el blanco).
- **Servidor:**
  - `POST /api/projects` acepta `settings` (resolución y fps), validados con las mismas reglas que el inspector y con dimensiones pares;
  - `GET /api/projects/local` (catálogo leído en solo lectura, con caché);
  - `GET /api/projects/thumb`, que solo sirve proyectos del catálogo;
  - `DELETE /api/projects/recent`.
- **Esquema del proyecto:** campo opcional `settings.format_locked`. Los proyectos anteriores siguen siendo válidos sin migración, pero **un proyecto creado eligiendo el formato no se abrirá con versiones anteriores** del editor (0.15.0 o antes).
- **Fallos encontrados al probar y corregidos:**
  - la fecha «modificado» tomaba la del `-wal` vacío que SQLite toca al leer, y decía «hace un momento» sin serlo;
  - un fallo en la pantalla de inicio dejaba toda la aplicación en blanco (ahora tiene su propia protección de errores).

## Sin versión — 2026-10-29 · Guardado automático (copias periódicas)

- **Botón de guardado automático en la barra superior**, junto a deshacer. El proyecto ya se guardaba con cada cambio, así que lo que añade son **copias de seguridad periódicas**:
  - una cada 5 minutos (2, 5, 10, 15 o 30, desde la flecha) si hubo cambios desde la anterior;
  - en `backups\<proyecto>\automaticas\`, con su propia rotación de 12, así que no desplazan las que se hacen al abrir el proyecto;
  - el ajuste se guarda en `app.db` y viene desactivado.
- **La flecha** ofrece también «Hacer una copia ahora» y «Abrir la carpeta de copias», esta solo en el programa instalado.
- **Al pasar el ratón**, el botón dice cuándo fue la última copia. Si una copia falla, muestra un punto rojo con el motivo y lo reintenta en la siguiente vuelta.
- **Arreglo de paso:** dos copias de seguridad en el mismo instante podían recibir el mismo nombre (el reloj de Windows avanza a saltos de unos 15 ms) y la segunda pisaba a la primera. Ahora el nombre es siempre único.
- **Servidor:**
  - `GET` y `PUT /api/autosave`, y `POST /api/autosave/now`;
  - un hilo comprueba cada 30 s si toca copia, bajo el mismo cerrojo que el resto de accesos al proyecto.

## Anteriores

El historial anterior al 2026-10-29 (fases 0 a 10 de la primera etapa del proyecto) no se incluye en esta publicación.
