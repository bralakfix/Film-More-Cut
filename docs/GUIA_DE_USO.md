# Guía de uso

Un recorrido por el editor, de abrirlo a exportar. Todo funciona sin conexión; lo único que se descarga son los modelos de IA, y solo cuando tú lo confirmas. Para instalarlo, ver [INSTALACION.md](INSTALACION.md).

## Pantallas: Inicio, Herramientas y Editor

Arriba a la izquierda cambias de pantalla. El editor sigue abierto por detrás mientras visitas las otras: al volver está todo como lo dejaste. Fuera del editor sus atajos de teclado no hacen nada y la reproducción se pausa.

**Inicio:**
- **Relación de aspecto:**
  - 16:9 (horizontal) y 9:16 (vertical) a mano;
  - en «Más»: 1:1, 4:3, 4:5, 21:9, 3:4 y personalizada.

  El marco de «Nuevo proyecto» toma esa forma.
- **Nuevo proyecto:** pide nombre, proporción, resolución y fotogramas por segundo.
  - El proyecto se crea con esos ajustes y el primer vídeo que añadas no los cambia. Si creas el proyecto sin elegir, el primer vídeo impone su formato, como antes.
  - Cancelar no crea nada.
- **Continuar:** el proyecto abierto o el último que abriste.
- **Accesos rápidos:** las herramientas más usadas, con un punto de color con su estado: verde funcional, ámbar parcial, azul en desarrollo, violeta requiere modelo, gris no disponible.
- **Proyectos locales:** los de la carpeta `projects\` y los recientes de otras carpetas.
  - Cada uno muestra el primer fotograma, la resolución, la proporción, los fps, la duración y cuándo se modificó. También avisa si faltan medios, si el archivo no se puede leer o si ya no está.
  - Puedes buscar, ordenar, ver en cuadrícula o en lista y actualizar.
  - El botón «…» de cada proyecto: abrir, mostrar en la carpeta, copiar la ruta o quitar de recientes. Ningún proyecto se borra desde aquí.

**Herramientas (caja de herramientas):** todas las funciones, con búsqueda, categorías, filtro de IA y de estado, y favoritas (la estrella).
- Pulsar una tarjeta te lleva a su sitio en el editor. Si necesita un clip seleccionado, un aviso dice dónde está.
- El botón ⓘ (o pulsar una que aún no existe) abre su ficha: qué hace, qué hay hoy, qué falta y si a este equipo le falta algún modelo.
- Si no tienes un proyecto abierto, la ficha te deja crear o abrir uno, y la herramienta se abre sola al entrar.

**Al cerrar o cambiar de proyecto** solo se pide confirmación si hay trabajos en curso (una exportación, una transcripción, un análisis), porque se cancelarían. Los cambios ya están guardados.

## El editor

Organizado como la mayoría de los editores de vídeo:
- **Arriba, la barra de menús:** **Archivo, Editar, Herramientas, Ver y Ayuda**, con todas las órdenes y sus atajos. A la derecha: el **guardado automático** (ver 1), deshacer, rehacer y **Exportar**.
- **Arriba a la izquierda, la biblioteca de recursos** (desde la 0.19.0): **Medios**, **Audio**, **Texto** (plantillas e ideas de la IA), **Stickers**, **Efectos**, **Transiciones**, **Filtros**, **Animaciones** y **Subtítulos** (transcribir, editar el texto, estilo, calidad y hablantes). Cada recurso es una tarjeta: «+» lo añade en el cabezal o a los clips seleccionados, y también se puede arrastrar a la línea de tiempo o encima de un clip.
- **En el centro, el visor:** el montaje, o el medio original.
- **A la derecha, el inspector:** cambia según lo seleccionado.
  - Un clip de vídeo: **Vídeo** (imagen, transformar, fotogramas clave, fundidos, seguimiento, reencuadre y herramientas del clip), **Audio**, **Color**, **Efectos** y **Velocidad**.
  - Un clip de audio: Audio y Velocidad.
  - Un gráfico: **Gráfico** y Vídeo.
  - Una pista: **Pista**.
  - Nada seleccionado: **Proyecto** (resolución y fotogramas por segundo) y **Audio** (medidas del montaje).
- **Abajo, la línea de tiempo.**

Los separadores entre las zonas se arrastran (o se mueven con las flechas al enfocarlos), y el tamaño se recuerda.

**Paneles extra:** Edición con IA, Comentarios e IA, Versiones, Historial, Tareas, Perfil y Memoria se abren desde **Herramientas** o **Ver**, en el lado derecho. La X los cierra y vuelve al inspector. Junto a las pestañas del inspector, un contador avisa de las tareas en curso y de los comentarios pendientes; al pulsarlo se abre su panel.

**Tareas:** cuando empieza un proceso largo (exportar, transcribir, separar hablantes, buscar momentos destacados…) se abre sola una ventana pequeña abajo a la derecha. No cambia el panel que tengas abierto ni te quita el teclado. Muestra cada tarea con su estado, el porcentaje, el tiempo que lleva, lo que falta y lo que reserva del equipo (GPU, CPU pesada, disco). **Cancelar** la detiene. **Detalles** enseña fechas y el error técnico, y **Copiar informe** los copia. **Reintentar** aparece en las tareas fallidas o canceladas que se pueden repetir con seguridad; antes de empezar comprueba otra vez el proyecto, los archivos y los modelos, y cada tarea se reintenta una sola vez. Reintentar una exportación exporta el montaje **tal como estaba cuando la pediste**, sin sobrescribir ningún archivo. Si todo termina bien, la ventana se pliega a los 10 s; si algo falla, se queda. Los botones de su cabecera la pasan al panel lateral, la minimizan o la cierran. Se desactiva en **Ver → Abrir Tareas al empezar un proceso largo**.

## 1. Proyectos y medios

- **Nuevo proyecto** (en el Inicio) crea un archivo `.vedit` en la carpeta `projects\`. Cada cambio se guarda al instante: si el programa se cierra a mitad de una edición, al reabrir están todas las operaciones confirmadas. Al abrir un proyecto se guarda una copia de seguridad en `backups\<proyecto>\` (las 10 últimas).
- **Guardado automático** (botón con el icono de la base de datos, arriba a la derecha): como el proyecto ya se guarda con cada cambio, este botón activa **copias de seguridad periódicas**. Mientras editas, guarda una copia cada 5 minutos si hubo cambios, en `backups\<proyecto>\automaticas\`, y conserva las 12 últimas. Activado, se ve en turquesa con el intervalo («5 min»); al pasar el ratón dice cuándo fue la última copia.
  - La flecha de al lado sirve para cambiar el intervalo (2, 5, 10, 15 o 30 minutos), para «Hacer una copia ahora» y para abrir la carpeta de copias (solo en el programa instalado, no en el navegador).
  - El ajuste se recuerda entre sesiones y vale para todos los proyectos. Viene desactivado.
  - Si una copia falla (por ejemplo, disco lleno), aparece un punto rojo en el botón y el motivo al pasar el ratón; el editor sigue funcionando y lo reintenta.
  - Para volver a una copia: cierra el proyecto y abre el archivo `.vedit` de la copia con «Abrir proyecto», o cópialo sobre el original.
- **Al cerrar el programa** (la X de la ventana) pregunta «¿Estás seguro de que deseas cerrar sin guardar?». «Guardar y salir» guarda una copia de seguridad del proyecto y cierra; «Estoy seguro» cierra sin la copia (los cambios ya están en el proyecto); «Cancelar» vuelve al editor. Si hay exportaciones u otras tareas en marcha, el aviso lo dice: se detienen al cerrar.
- **Importar** acepta video (MP4, MOV, MKV, AVI, WebM…), audio (WAV, MP3, AAC, FLAC…) e imágenes. Los archivos originales **nunca se modifican**. Los formatos que el visor no reproduce (MKV, HEVC de 10 bits) tienen un *proxy* que se genera solo, con barra de progreso en **Ver → Tareas**.
- Si mueves o borras un original, el medio aparece «sin conexión» y la exportación lo avisa antes de empezar.

## 2. Línea de tiempo

| Tecla | Acción |
|---|---|
| Espacio | Reproducir / pausar |
| `S` | Dividir el clip en el cabezal |
| Supr / Retroceso | Eliminar (con Mayús, cierra el hueco) |
| ← / → | Un fotograma (con Mayús, un segundo) |
| Inicio / Fin | Al principio / al final |
| `N` | Imán (ajuste a cortes y a los comentarios) |
| `+` / `−` | Más / menos zoom de la línea de tiempo |
| Ctrl+Z / Ctrl+Y | Deshacer / rehacer (cualquier operación, también las de la IA) |
| Ctrl+C / Ctrl+X | Copiar / cortar los clips seleccionados (y los vinculados a ellos) |
| Ctrl+V / Ctrl+Mayús+V | Pegar en el cabezal / pegar insertando (abre hueco y desplaza lo que sigue) |
| Ctrl+Alt+V | Pegar atributos del clip copiado (transformación, opacidad, fundidos, color, efectos, máscara, audio) |
| Mayús+I / Mayús+O | Insertar / sobrescribir en el cabezal el medio elegido en la biblioteca (en la pista seleccionada o la primera compatible) |
| Ctrl+Alt+D | Separar el audio de los clips de vídeo seleccionados |
| Ctrl+L / Ctrl+Mayús+L | Vincular / desvincular clips |
| Ctrl+G / Ctrl+Mayús+G | Agrupar / desagrupar los clips seleccionados |
| Alt + arrastrar | Mover solo ese clip aunque esté vinculado o agrupado |
| `M` | Marcador en el cabezal (si ya hay uno ahí, lo abre) |
| Mayús+M | Editar el marcador del cabezal o el anterior |
| Mayús+↑ / Mayús+↓ | Ir al marcador anterior / siguiente |

Arrastra clips para moverlos, sus bordes para recortarlos, y suelta medios en una pista vacía para crearla. Pistas de video, audio, voz, música y gráficos; cada una se puede bloquear (candado), silenciar (altavoz), poner en solo (auriculares) u ocultar (ojo, solo en vídeo y gráficos) con los iconos de su cabecera.

**Barra de iconos** (encima de las pistas): al pasar el ratón por un icono ves su nombre y su atajo. De izquierda a derecha:
- dividir, eliminar y eliminar cerrando el hueco;
- copiar, pegar (la flecha abre: pegar, insertando, sobrescribiendo o atributos), insertar y sobrescribir el medio elegido;
- agrupar, vincular y separar audio;
- marcador y añadir pista (la flecha elige el tipo);
- a la derecha: imán, zoom (−, deslizador, +) y ajustar el montaje a la ventana.

**Clic derecho en un clip:** cortar, copiar, pegar, eliminar, dividir, separar audio, silenciar el clip, abrir su Velocidad, Color o Efectos en el inspector, pegar atributos, agrupar, vincular, añadir un marcador o un comentario en el cabezal e imán. Si el clip no estaba seleccionado, lo selecciona (con su grupo). En una pista bloqueada solo deja copiar y lo que no cambia el clip. **En una zona vacía de pista:** pegar, pegar insertando, seleccionar todo, marcador e imán.

**Transformar** (inspector → Vídeo → Transformar): rotación (también con keyframes), voltear horizontal o vertical, recorte por cada lado (oculta bordes sin mover lo que queda; no se combina con el zoom) y punto de anclaje (alrededor del que gira y se escala; 50 % = centro).

**Audio separado y vínculos:** «Separar audio» pasa el sonido de un clip de vídeo a una pista de audio, silencia el del vídeo y los deja vinculados (icono de cadena en el clip): se mueven, recortan, dividen y eliminan juntos. Para cambiar la velocidad de un clip vinculado, desvincúlalo primero.

**Insertar y sobrescribir:** insertar parte el clip que hay en el cabezal y desplaza lo que sigue en esa pista (y los clips vinculados); sobrescribir sustituye lo que hay debajo sin mover nada. Al abrir un proyecto creado con una versión anterior, el editor lo actualiza al formato nuevo y guarda antes una copia del original en `backups\<proyecto>\migraciones\`.

**Seleccionar con un recuadro:** mantén el clic izquierdo en un hueco vacío de una pista y arrastra: se seleccionan todos los clips (video, audio, títulos…) que toque el recuadro, en todas las pistas que cubra. Con Ctrl o Mayús se añaden a los ya seleccionados. Si llevas el ratón al borde de la línea de tiempo, la vista se desplaza sola (a los lados y arriba o abajo) y el recuadro sigue empezando donde lo empezaste.

**Seleccionar varios clips con clics:**
- **Clic:** elige ese clip (y su grupo).
- **Ctrl+clic:** lo añade a la selección o lo quita.
- **Mayús+clic:** elige el **rango** entre el último clip que elegiste y el que pulsas. En la misma pista son los clips entre los dos; entre pistas distintas, todos los clips de esas pistas (y de las que haya en medio) que caigan en ese intervalo de tiempo. Sustituye la selección anterior.
- **Ctrl+Mayús+clic:** añade ese rango a lo que ya tenías.
- **Esc:** quita la selección (se puede cambiar en Ayuda → «Atajos de teclado…»). Dentro de un diálogo, un campo de texto o la ventana de Tareas, Esc hace lo suyo y no toca la selección.

Al **mover clips**, si llevas el ratón al borde izquierdo o derecho, la vista se desplaza sola. Al recortar, no.

**Agrupar:** selecciona varios clips (de cualquier pista y momento) y pulsa «Agrupar» (Ctrl+G): llevan el icono de grupo y se seleccionan, mueven, copian y eliminan juntos (también el audio vinculado a cualquiera de ellos). Cada uno se recorta por separado. Alt + clic o Alt + arrastrar actúa sobre uno solo. «Desagrupar» (Ctrl+Mayús+G) los separa.

**Clips compuestos (secuencias anidadas):** elige varios clips, clic derecho → «Crear clip compuesto». Pasan a un solo clip (verde, con el icono de capas) en la pista de vídeo más alta de la selección y en el mismo tramo; el audio vinculado va con ellos.
- **Ajustes de grupo:** posición, escala, giro, opacidad, fundidos, modo de fusión, color, efectos, velocidad y transiciones se aplican al conjunto.
- **Editar dentro:** doble clic en el compuesto (o «Abrir» en el inspector). La línea de tiempo muestra sus pistas y, encima, la barra «Montaje principal › nombre»: pulsa «Montaje principal» para volver. Dentro valen todas las herramientas de clips y pistas, pero no los marcadores ni los subtítulos, que son del montaje principal.
- **Copias:** si copias un compuesto, las copias comparten el contenido: un cambio dentro se ve en todas. Puedes meter un compuesto dentro de otro, hasta 4 niveles.
- **Deshacer el compuesto** (clic derecho o inspector): devuelve los clips a su sitio, recortados a lo que mostraba. Si el compuesto tiene ajustes propios (escala, opacidad, efectos…), quítalos antes. El nombre se cambia en el inspector.
- **Vista previa:** el visor muestra los compuestos desplegados. Si el compuesto tiene color, efectos, máscara, fundidos o keyframes propios, o algún clip de dentro se sale del cuadro, avisa de que la vista es aproximada; «Renderizar» y la exportación lo muestran exacto. Dentro de un compuesto, la fusión de un clip se exporta como «normal»: ponla en el compuesto.
- **Exportar:** cada compuesto se renderiza antes, sin pérdida, y se guarda en la caché. La primera exportación tarda más y ocupa espacio en disco (mucho con vídeo de cámara); las siguientes reutilizan lo renderizado si no cambió.

**Marcadores:** el icono de la bandera o `M` pone una bandera en la regla, en el cabezal. Doble clic en la bandera (o Mayús+M) para darle nombre, color y comentario, moverla al cabezal o quitarla. Señalan un instante del montaje: no se mueven al recortar o desplazar clips. Las versiones guardadas los conservan. Cada marcador abre un **capítulo** al exportar (ver 8), y desde su diálogo puedes «Añadir la barra de capítulos al vídeo» (un gráfico con el avance y el título del capítulo actual).

**Franja «Comentarios»** (entre la regla y las pistas): los comentarios se escriben al ritmo de la línea de tiempo.
- **Añadir:** un clic en la franja abre un editor en ese punto (y lleva allí el cabezal); «+» (o el clic derecho en la franja) lo abre en el cabezal. No hay atajo de teclado. Ctrl+Intro guarda y Esc cancela.
- **Editar:** doble clic en una burbuja (o selecciónala e Intro).
- **Mover:** arrastra la burbuja; se ajusta a fotograma y, con el imán, a cortes, cabezal, marcadores y otros comentarios. Al moverlo se vuelve a anclar al contenido de su nuevo punto, así que después sigue a ese contenido si recortas o desplazas clips.
- **Clic derecho** en una burbuja: editar, ir a ese punto, mover al cabezal, tipo, estado, interpretar con la IA o eliminar. En la franja vacía: añadir aquí o en el cabezal, abrir el panel de comentarios o plegar la franja.
- El color de la burbuja indica el estado (pendiente, procesado, aceptado, rechazado); con borde discontinuo, su sección ya no está en el montaje. Todo se deshace con Ctrl+Z.
- **Comentarios juntos:** si a la escala actual varias burbujas quedarían una encima de otra, se ven como una sola con el número. Al pulsarla (o con el clic derecho) sale la lista; cada comentario tiene ahí sus opciones de siempre (editar, ir, mover al cabezal, tipo, estado, eliminar). Acerca la línea de tiempo para separarlas. Agruparlas no cambia nada de los comentarios ni de las notas.

**Fotograma** (botón con una cámara, bajo la vista previa): guarda el fotograma del cabezal como PNG en `exports\`, exactamente como saldría en la exportación (color, efectos, gráficos y, si se ven, los subtítulos).

**Herramientas del clip de vídeo** (Propiedades, con un clip seleccionado):
- **Estabilizar:** analiza el temblor de la cámara en segundo plano (Ver → Tareas) y lo compensa al exportar, ampliando un poco la imagen. El suavizado se cambia después sin volver a analizar. La vista previa muestra el clip sin estabilizar.
- **Escenas:** «Detectar escenas» busca los cambios de plano; después puedes «Dividir en N clips» o «Guardar como secciones» del medio. Con sensibilidad alta detecta también cambios suaves (y los destellos cuentan como cambio).
- **Reproducir al revés:** genera una copia del tramo del clip al revés (imagen y sonido) en la carpeta `invertidos\` junto al proyecto y el clip la usa; el original no se toca. Pulsa otra vez para volver a la reproducción normal. Si el clip está vinculado a su audio, desvincúlalo primero.

**Curvas de los keyframes:** en la lista de keyframes, el desplegable de cada uno dice cómo se llega al siguiente. «Personalizada (Bézier)» abre un pequeño editor: arrastra los dos puntos (o escribe sus valores) para que el movimiento arranque lento, frene al final o se pase y vuelva («Rebote»). Los presets son un buen punto de partida.

**Máscara de pista:** para que un vídeo se vea solo dentro de un texto o de una forma, pon el texto o la forma en la pista justo encima del vídeo y, con el vídeo seleccionado, en Propiedades → Imagen elige «Máscara de pista: alfa de la pista de encima» (o «luminosidad», si la máscara es una imagen en blanco y negro). «Invertir» hace que se vea fuera. El visor sigue mostrando las dos pistas mientras editas; para ver el resultado usa «Renderizar».

**Vista previa renderizada:** algunas cosas solo se aplican al exportar (mosaico de caras, efectos de voz, ecualizador de 3 bandas, reducción de ruido…). Para verlas y oírlas antes, pulsa «Renderizar» bajo el visor y elige lo seleccionado, 10 s desde el cabezal o todo el montaje: se prepara a baja resolución (unos segundos) y se abre en la pestaña «Renderizado». Sirve también para revisar con fluidez un tramo muy cargado. Si cambias algo, la pestaña te avisa de que hay que volver a renderizar.

**Diseños de la interfaz:** en Ver → «Diseños de la interfaz…» eliges cómo se reparte la pantalla: «Edición» da más alto a la línea de tiempo, «Visor grande» oculta las zonas laterales, «Color» y «Audio» abren el inspector ancho en esas pestañas y «Subtítulos» ensancha la biblioteca de subtítulos. Ajusta las zonas a tu gusto y «Guardar el actual» con un nombre para volver a él. En Ver también puedes ocultar o mostrar las bibliotecas y el inspector.

**Organizar la biblioteca:** escribe en el buscador para filtrar por nombre, carpeta o etiqueta (sin preocuparte de tildes ni mayúsculas). Las pestañas muestran todos los medios, los favoritos (la estrella de cada uno), los que no tienen carpeta y cada carpeta. Crea carpetas con el botón de carpeta y **arrastra un medio a una pestaña** para guardarlo allí; con una carpeta elegida puedes renombrarla o borrarla (sus medios no se pierden). Con un medio elegido, debajo de la lista eliges su carpeta y le añades etiquetas separadas por comas. Los archivos no se mueven de su sitio.

**Medios que faltan:** si mueves o renombras los archivos originales, la biblioteca avisa («Falta 1 medio»). «Buscar en una carpeta…» los encuentra en esa carpeta y sus subcarpetas (comprueba que sea el mismo archivo, aunque se haya copiado a otra unidad); «Relocalizar…» en un medio deja elegir su archivo. Si eliges un archivo distinto, pide confirmación. Se puede deshacer.

## 3. Subtítulos

Pestaña **Subtítulos**. «Transcribir» usa Whisper en este equipo (en la GPU si hay una compatible). Cada palabra lleva su tiempo y su confianza; las dudosas se marcan para revisar. Se pueden corregir, dividir, unir y ajustar. Los subtítulos siguen al contenido: si cortas o mueves clips, se recolocan solos. Estilos incluidos y propios, con tres modos (convencional, resaltado, palabra a palabra). Se pueden grabar en la imagen, añadir como pista seleccionable (MP4/MKV) o exportar como `.srt`, `.vtt` o `.ass`.

**Probar un estilo antes de aplicarlo.** En Subtítulos → **Estilo**, arriba hay una **muestra** dibujada igual que al exportar. Tiene el lienzo del proyecto, un fondo de cuadros y un bucle de unos 3 s para ver el resaltado y las animaciones.
- **Probar:** todo lo que cambies (fuente, tamaño, colores y color de la sombra, contorno, caja de fondo, posición, márgenes, caracteres por línea, líneas máximas, modo, animaciones o un estilo guardado) se ve en la muestra al momento, también mientras arrastras un deslizador o eliges un color. El visor y el proyecto **no cambian**, y no se añade nada al historial.
- **Texto de muestra:** escribe el que quieras. Las líneas se parten solas, como al exportar.
- **Aplicar** lleva todos los cambios al proyecto en **un solo paso** (Ctrl+Z lo deshace). **Cancelar** vuelve al estilo del proyecto.
- **El borrador se conserva** aunque cambies de pestaña o de panel; se descarta al pulsar «Cancelar» o al abrir otro proyecto.
- **Si el proyecto cambia mientras pruebas** (Ctrl+Z, o arrastras el subtítulo en el visor), lo que no hayas tocado en el borrador se actualiza solo. Si cambió algo que también estabas cambiando tú, se avisa y eliges «Mantener mis cambios» o «Usar los del proyecto» antes de aplicar.
- **«Guardar este estilo»** guarda lo que ves en la muestra como estilo propio; el proyecto no cambia hasta «Aplicar».

**Mover los subtítulos con el ratón.** En el visor, pasa el ratón por encima de un subtítulo: aparece su recuadro y el cursor de mover. Arrástralo a donde quieras y suéltalo. La ubicación queda en «Libre» (Estilo → Posición) y vale para **todos** los subtítulos del proyecto, también al exportar. Ctrl+Z lo deshace; para volver abajo, elige «Abajo» en el estilo.

**Revisar ortografía** (biblioteca Subtítulos → Calidad; hace falta el modelo de lenguaje local): propone correcciones de tildes, letras confundidas y palabras mal reconocidas, mostrando qué cambia en cada subtítulo. Desmarca las que no quieras y «Aplicar»: un solo paso deshacible que conserva los tiempos de las palabras. No cambia tu forma de hablar; corrige más o menos dos de cada tres erratas, así que conviene repasar igualmente.

**Traducir los subtítulos** (hace falta el modelo de lenguaje local): en Subtítulos → Texto, elige el idioma y «Traducir». Al terminar puedes **guardar el SRT o VTT traducido** sin cambiar el proyecto (por ejemplo, para subir varios idiomas a YouTube) o **usarlo en el montaje**, que sustituye los subtítulos (Ctrl+Z vuelve al original). Cada subtítulo traducido dura lo mismo que el original. Revisa la traducción: es de un modelo local y puede fallar con la jerga.

**Cortar por texto.** En Subtítulos → «Cortar por texto» la transcripción del montaje aparece como texto corrido. Clic en una palabra lleva el cabezal a ese punto; Mayús+clic elige hasta otra palabra; **Supr** (o «Cortar») quita del montaje lo que dicen, en todas las pistas y cerrando el hueco. Ctrl+Z lo deshace. Se corta del principio de la primera palabra al comienzo de la siguiente, con como mucho medio segundo de la pausa de detrás; revisa el corte en el visor, porque los tiempos de la transcripción pueden desviarse unas centésimas. Los marcadores y comentarios no se mueven con el corte.

## 4. Edición con IA

Pestaña **IA**. Analiza la voz y **propone** qué quitar: pausas largas, muletillas («eh», «este», «o sea»…), repeticiones y falsos arranques, cada uno con su motivo y su confianza. Tres niveles (conservador, equilibrado, ajustado). Revisas, aceptas o rechazas, y aplicas como **una sola operación deshacible**. Puedes generar un video de revisión antes de aplicar. Nada cambia sin tu aceptación.

## 5. Audio, color, efectos y gráficos

- **Audio:** medidores (sonoridad, picos, recortes, ruido), reducción de ruido con comparación A/B, zumbido, ecualizador, compresor, ducking automático (la música baja bajo la voz) y keyframes de volumen.
- **Panorámica:** en Propiedades → Audio, de −100 % (todo por la izquierda) a 100 % (todo por la derecha). Hacia un lado, el sonido del canal contrario se va mezclando en ese lado, sin perderse.
- **Atajos de teclado:** Ayuda → «Atajos de teclado…». Busca la acción, pulsa «Añadir» y después la combinación que quieras (Esc cancela). Si esa tecla ya hacía otra cosa, se le quita a la otra y te lo dice. «De fábrica» o «Restablecer todos» vuelve a las de siempre. Los menús muestran tus teclas.
- **Modos de fusión:** en Propiedades → Imagen, «Fusión» cambia cómo se mezcla el clip con lo que tiene debajo: «Multiplicar» oscurece (sirve para texturas y sombras), «Trama» aclara (luces, destellos), «Superponer» da contraste, «Añadir» suma la luz… Se ve igual en el visor y al exportar.
- **Multicámara:** importa los vídeos de todas las cámaras, pon el de la principal en la línea de tiempo y, con él seleccionado, en Propiedades → Vídeo → «Multicámara» marca las demás y «Crear multicámara» (se sincronizan por el sonido, así que todas deben haberlo grabado). Después, la cuadrícula muestra cada cámara en el instante del cabezal: pulsa una, o las teclas 1–9, para cambiar a ella desde ahí, también mientras reproduces. Cada cambio corta el clip; los trozos se recortan como cualquier clip y se pueden volver a cambiar. Ctrl+Z deshace el último cambio.
- **Ritmo:** con un clip de música seleccionado, en Audio → «Ritmo», «Marcar el ritmo» pone un marcador morado en cada tiempo (elige «Cada 2/4/8 tiempos» para menos). Los clips se pegan a los marcadores al moverlos, así que puedes cortar al ritmo. Si salen el doble de marcadores de los que oyes (pasa con canciones lentas), usa «Cada 2 tiempos».
- **Sincronizar audio externo:** importa el audio de la grabadora o del micrófono de solapa, selecciona el clip de la cámara y en Audio → «Sincronizar audio externo» elige esa grabación. Se coloca alineada debajo, vinculada al clip (se mueven juntos) y con el sonido de la cámara en silencio (casilla). Necesita que las dos grabaciones oigan lo mismo durante un rato.
- **Mezclador:** arriba en Audio, una tira por pista con sonido: el medidor se mueve mientras reproduces (verde, ámbar desde −6 dB y rojo si satura), el deslizador vertical es el volumen de la pista, el pequeño su panorámica, **M** la silencia y **S** la deja sola. La tira «General» mide la salida. Doble clic en un deslizador lo vuelve a 0.
- **Efecto de voz:** en Audio, «Efecto de voz»: grave, aguda, ardilla, monstruo, robot, teléfono, radio antigua o eco. No cambia la duración del clip. Se oye al exportar y con «Comparar»; al reproducir en el editor todavía no.
- **Ecualizador paramétrico:** en Audio, «Añadir banda» (hasta 6): campana (con su anchura Q), estante de graves o estante de agudos, con frecuencia y ganancia. Arrastra los puntos de la curva o escribe los valores. La panorámica y este ecualizador **se oyen al reproducir** igual que en la exportación (los demás filtros, solo al exportar o en la comparación A/B).
- **Color:** exposición, contraste, saturación, temperatura, matiz, sombras y altas luces, curva, balance de blancos, presets, LUT `.cube` y antes/después. La vista previa coincide con lo que se exporta. **Color automático** (con intensidad) analiza varios fotogramas de cada clip seleccionado y ajusta temperatura, matiz, exposición y contraste; si no hay zonas grises o blancas, no toca el blanco. **Guardar como LUT (.cube)** lleva la corrección de un clip a otro programa o proyecto.
- **Igualar con otro clip:** en Color, elige la «Referencia» (los clips con imagen del montaje que no tienes seleccionados) y pulsa «Igualar». Ajusta las ruedas de sombras y luces de los clips seleccionados para que su brillo, contraste y tono se parezcan a los de la referencia (la rueda de medios vuelve a 0; lo demás se conserva). Funciona mejor entre tomas de una misma escena; si las imágenes son muy distintas, avisa de que las ruedas no llegan. Ctrl+Z lo deshace.
- **Monitores:** en Color, «Monitores» mide el fotograma del cabezal tal como se exporta: el histograma (rojo, verde, azul y luminancia), la forma de onda (abajo negro, arriba blanco, de izquierda a derecha como la imagen) y el vectorscopio (tono y saturación, con marcas para cada color). Avisa si hay zonas recortadas en negro o blanco puro. Se vuelven a medir solos al confirmar un cambio de color.
- **Ruedas de color y HSL:** en Color, las ruedas de sombras, medios y luces tiñen y aclaran cada zona (arrastra el punto o usa las flechas; doble clic lo centra), y «HSL por color» cambia el matiz, la saturación y la luminosidad de un solo color (por ejemplo, apagar los azules del cielo o hacer más cálidos los tonos de piel). Se ven igual en la vista previa y al exportar.
- **Efectos y transiciones:** 14 efectos (entre ellos grano de película, **reducir ruido**, quitar parpadeo y desenfoque de movimiento; estos tres últimos solo se ven al exportar: compruébalos con «Fotograma»), máscaras, zoom con foco y 11 transiciones entre clips pegados.
- **Mover un gráfico en el visor:** haz clic sobre él (se selecciona y se marca con un recuadro) y arrástralo. Al soltar se guarda su posición, igual que «Posición» en el inspector, y se deshace con Ctrl+Z. Si su posición está animada con keyframes, hay que moverlo desde los keyframes.
- **Gráficos superpuestos en el visor:** el clic elige el de arriba.
  - **Alt+clic** elige el de debajo; cada Alt+clic en el mismo punto baja uno más y, tras el último, vuelve al de arriba. Si mueves el ratón, cambias de instante o cambia el proyecto, el recorrido empieza otra vez desde arriba.
  - **Alt+arrastrar** mueve el gráfico elegido aunque tenga otro encima.
  - **Clic derecho** sobre ellos: «Elementos aquí» los enumera de arriba abajo con su nombre y su pista, para elegir uno. «Traer adelante» y «Enviar atrás» suben o bajan **la pista entera** del gráfico una posición entre las pistas que se ven (las de audio no cuentan). Es la regla de capas del editor: la pista de arriba se dibuja encima, también al exportar. Cada cambio se deshace con Ctrl+Z y no mueve ningún clip en el tiempo.
  - Con una pista bloqueada, o si el cambio separaría una **máscara de pista** de su clip, no se cambia el orden y se avisa.
- **Gráficos:** 12 plantillas (título, rótulo, tarjeta, indicador numérico, comparativa…). La IA puede **proponer** gráficos a partir de lo que se dice; tú aceptas o rechazas.

**Efectos por tramo.** En el inspector de un clip, **Efectos por tramo** cambia el **color** (más o menos brillo, contraste, saturación, blanco y negro, más cálido o más frío), el **volumen** (dB) o la **velocidad** (25–400 %) solo entre dos instantes («Desde» y «Hasta», en segundos; «Desde el cabezal» toma 2 s desde la posición actual). El clip se corta en los bordes del tramo y el resto no cambia; su audio vinculado también se corta. Es un solo paso de deshacer. Debajo se listan los efectos con su tramo: clic para ir a él y **Quitar** para deshacerlo (vuelve el valor anterior; **los cortes se quedan**). Se pueden poner color, volumen y velocidad en el mismo tramo, pero no dos del mismo tipo. La velocidad desplaza los clips siguientes de la pista y no se puede en un clip vinculado a su audio (desvincúlalo antes).

## 5 bis. Rampas de velocidad, máscaras avanzadas, seguimiento y versiones

- **Rampa de velocidad** (inspector → Velocidad → Rampa de velocidad, con un clip de video): elige una plantilla (acelerar, frenar, cámara lenta en el medio…) o edita los puntos (posición en el clip y velocidad de 0,25× a 4×). El programa la hace en escalones suaves; el audio conserva su tono y los subtítulos y los keyframes siguen a la imagen. «Rehacer la rampa» cambia los puntos; «Quitar rampa» vuelve a un clip normal. Marca «Mover los clips siguientes» si la rampa cambia la duración.
- **Máscaras** (inspector → Efectos → Máscara): elipse, rectángulo, rectángulo redondeado, polígono regular (3 a 12 lados), estrella y polígono libre (tus puntos). Con «+ Otra forma» sumas, restas o intersecas hasta 4 formas más (un marco con un hueco, por ejemplo). La miniatura muestra en blanco lo que queda del clip, e «Invertir» deja ver lo de fuera.
- **Seguimiento de movimiento** (inspector → Vídeo → Seguimiento): pon el cabezal en un fotograma del clip, pulsa «Elegir el objeto», haz clic sobre él y ajusta su tamaño; «Seguir desde el cabezal» lo sigue hasta el final del clip (en este equipo, sin modelos). Después, **«Pegar al objeto»** hace que otro clip (un gráfico, un rótulo) se mueva con él —quédate con el gráfico donde lo pusiste y seguirá el movimiento— o **«Seguir con el zoom»** amplía el clip y centra la ventana en el objeto. Si el programa pierde el objeto, el seguimiento termina ahí y te lo dice. Todo se deshace de una vez y los keyframes se pueden retocar.
- **Versiones** (Herramientas → Versiones del montaje): «Guardar la actual» hace una copia de la línea de tiempo; «Generar versión corta» (a la duración que pidas) o «limpia» (solo pausas, muletillas y repeticiones) crea otra sin tocar tu montaje. El Detalle muestra qué frases se quitaron y por qué método. «Usar como montaje» la pone como la actual (se puede deshacer) y «Vista previa» o «Exportar» la exportan sin cambiar nada. Hace falta tener los subtítulos.

## 5 ter. Caras, ruido por modelo y hablantes (modelos pequeños; se descargan con tu confirmación)

- **Reencuadre por caras** (inspector → Vídeo → Reencuadre por caras, con un clip de video): «Buscar caras en el clip» detecta las caras con YuNet (0,22 MB); elige la persona, el suavizado de la cámara y el zoom («automático» llena el cuadro, útil al pasar un video horizontal a un proyecto vertical) y pulsa «Reencuadrar». El zoom sigue a la persona; cuando el plano cambia, la cámara salta en vez de barrer. Se deshace de una vez y los keyframes se pueden retocar. El clip no puede tener ya zoom propio.
- **Ruido por modelo** (inspector → Audio → Reducción de ruido por modelo): «Limpiar el audio con el modelo» (DeepFilterNet3, 25,7 MB) crea una copia limpia del audio del medio —el original no se toca— y el clip la usa al exportar. La reproducción del editor sigue con el audio original: compáralos con «Comparar (A · B)». Intensidad suave, media o máxima. «Volver al audio original» lo deshace. Está pensado para voz.
- **Hablantes** (biblioteca Subtítulos → Hablantes; hace falta tener los subtítulos): «Separar hablantes» (34 MB) detecta quién habla en el medio; si sabes cuántas personas son, dilo (es más fiable). Cambia los nombres («Hablante 1» → «Ana») y «Etiquetar los subtítulos» escribe el nombre en cada palabra (se ve en cada subtítulo). **Cada hablante sale con un color de texto distinto**, en el visor y en el video exportado; se cambia en «Color del texto de cada hablante». La casilla «Escribir el nombre delante» pone «Ana: …» en la imagen y en los `.srt`; en `.vtt` el nombre va siempre como etiqueta de voz. Dos voces muy parecidas pueden confundirse. **Corregir quién habla en un subtítulo:** selecciónalo y elige en «Hablante» (o «Otro nombre…»); se deshace con Ctrl+Z. **Reconocer voces:** cuando un hablante ya tenga su nombre, pulsa «Guardar voz»: la próxima vez que separes hablantes (en este u otro proyecto), quien suene claramente a esa voz saldrá con su nombre y la marca «voz reconocida»; luego pulsa «Etiquetar los subtítulos». Si no está seguro, lo deja sin nombre para que lo pongas tú. **Con frases elegidas por ti** (más fiable): selecciona un subtítulo donde hable esa persona sola, pulsa «Muestra de voz» y repite con varios; arriba de la lista elige de quién es y pulsa «Guardar voz» (hacen falta al menos 2 s de voz). Las voces se ven y se borran en «Voces guardadas»; se quedan solo en este equipo. Los análisis hechos antes de esta función no tienen huella: vuelve a separar.

**Mosaico de caras.** Inspector → Vídeo → «Caras: reencuadre y mosaico»: «Buscar caras en el clip», marca las personas que no deben verse y «Pixelar las caras elegidas». El mosaico las sigue cuando se mueven y solo aparece mientras se ven. No se ve en la vista previa: compruébalo con «Fotograma». YuNet no detecta caras de perfil, muy pequeñas o tapadas; revisa el resultado antes de publicar.

## 5 quater. Medio original: secciones, momentos destacados y notas

Pestaña **Medio original** (arriba, junto a «Montaje»): es el respaldo, **nunca se modifica**. Debajo del visor:
- **Secciones:** pon el visor en el punto de inicio y pulsa «Entrada» (o la tecla I), ve al final y pulsa «Salida» (O), escribe un nombre si quieres y «Guardar sección». Puedes tener muchas. Marca las que quieras y «Añadir las marcadas a la línea de tiempo» (se colocan una tras otra, al final), o «Añadir» una sola. «Dividir el medio en partes de N min» crea las secciones de golpe. «Ajustar» carga la entrada y la salida de una sección para cambiarlas. Quitar una sección no borra nada del medio.
- **Momentos destacados:** «Buscar momentos destacados» pide a la IA los tramos más intensos (volumen y ritmo de la voz, exclamaciones y lo que se dice; con los subtítulos mejora). No ve la imagen: en un video de juego los efectos fuertes pueden confundirse con emoción.
  - **Antes de buscar:**
    - Elige **cuántos** (1–80) y **cuánto dura cada uno** (5 s–5 min). «Usar como predeterminada» la recuerda para la próxima vez.
    - Elige **todo el medio** o **solo estos tramos**: añade tramos con la entrada y la salida (I/O) o con las secciones marcadas, y corrige sus tiempos escribiéndolos (`1:05`, `1:02:05`).
    - Un tramo que se sale del medio, dura menos de 5 s o pisa a otro se marca en rojo antes de buscar. Los tramos contiguos se unen.
  - **Mientras busca:** se ve el progreso con **Cancelar**, y también en la ventana de Tareas. Si falla o la cancelas, aparece **Reintentar**.
  - **Resultados:**
    - Salen en orden cronológico, con sus notas (por ejemplo, si destacan menos de los pedidos), y se pintan sobre la forma de onda.
    - El desplegable de la cabecera muestra búsquedas anteriores.
  - **En cada momento:**
    - **▶** lo reproduce de inicio a fin.
    - El nombre se puede escribir.
    - **Duración** + **Aplicar** lo recalcula sin tocar los demás. Si pisaría a un vecino, se recorta hasta su borde y lo avisa.
    - **Ajustar a mano** pone su inicio y fin en la entrada y la salida para moverlos y **Guardar inicio y fin**. Si pisa a otro, lo dice y puedes corregirlo.
    - **↑/↓** cambian el orden (con **Volver a cronológico** para deshacerlo).
    - **X** lo quita de la búsqueda, tras confirmarlo, porque no se puede deshacer.
  - **Guardar:**
    - «Guardar marcados» o «Guardar todos» los convierte en secciones en el orden de la lista, sin duplicar los ya guardados.
    - «Enviar marcados a la línea de tiempo» guarda los que falten y los añade al final del montaje en ese orden. Son **dos pasos** en el historial: para deshacerlo, deshaz dos veces.
    - «Duración de todos» cambia todos a la vez; los que ya no quepan sin pisar a otro se quitan, y se avisa antes.
- **Notas e ideas:** escribe una idea en el instante que estás viendo y «Añadir nota» (o Ctrl+Enter). Queda anclada a ese punto del original: cuando esa parte esté en la línea de tiempo aparece allí (marcador) y en **Herramientas → Comentarios e IA** la IA puede convertirla en un cambio.
  - **El recuadro** se agranda arrastrando su esquina y recuerda la altura.
  - **Lo que escribes** (texto y tipo) se guarda solo como borrador en este equipo, uno por proyecto y medio. Si cambias de pestaña o de medio, o cierras el programa, sigue ahí. Se borra al añadir la nota. Si el equipo no puede guardarlo, el aviso te lo dice: añade la nota antes de cerrar. El borrador no viaja con el proyecto a otro ordenador.
  - **En la lista** eliges ver las notas de **este medio** o de **todo el proyecto**. Cada nota dice si ya está en la línea de tiempo y qué hizo la IA con ella.
    - Pulsa su tiempo para ir allí.
    - **📍** la mueve al instante que estás viendo, sin perder su texto, tipo ni estado.
    - **✏** edita el texto y el tipo.
    - **X** la borra (pide confirmación).
    - Mover y borrar se deshacen con Ctrl+Z.
  - **En la forma de onda** las notas se ven como líneas rosas, distintas de los momentos destacados.

## 6. Comentarios que la IA convierte en cambios

Anota «Baja la música», «Quita esta frase», «Pon un título con "Gran estreno"», «Aquí habla Ana, no Luis» en el punto exacto (o **arrastra en la franja** para señalar un tramo, de qué segundo a qué segundo), en la franja «Comentarios» de la línea de tiempo (ver 3) o en **Herramientas → Comentarios e IA**. **Interpretar pendientes** los convierte en propuestas con su resumen y la duración del montaje antes y después. Lo destructivo o ambiguo pide confirmación; puedes ver una vista previa, aplicar varias a la vez (un solo paso) y **revertir**. El panel enseña **cómo va cada paso**: una barra mientras la IA interpreta o se prepara la vista previa, y si está en cola, a qué tarea espera (por ejemplo «Separar hablantes»). Al aplicar confirma qué cambió, con un botón para **ir al cambio**. La vista previa solo exporta los segundos que rodean el comentario (3 s antes y 8 s después), así que tarda poco aunque el video dure horas. Más detalle en [MEMORIA_Y_PERFILES.md](MEMORIA_Y_PERFILES.md).

**Imágenes y stickers desde un comentario.** Debajo del texto del comentario están **Imagen…** (importa una imagen del equipo al proyecto: PNG, JPG, WebP, GIF…; también puedes elegir una que ya esté en Medios) y **Sticker…** (destello estelar, sello verificado, bocadillo, etiqueta «Nuevo», sello de oferta, flecha, flecha indicadora, marco luminoso y visor REC). **Dónde** elige una de 9 posiciones (arriba a la izquierda… abajo a la derecha); el marco, el visor REC y la flecha indicadora tienen un sitio fijo. Con un adjunto puedes dejar el texto vacío. Al interpretar, la imagen o el sticker se pone como gráfico **en el tramo del comentario** (o 4 s si es un punto, o lo que digas: «durante 5 s»), y se aplica y deshace como cualquier propuesta. También se entiende sin adjuntar: «pon un sticker de estrella arriba a la derecha». Si pides «una imagen de una explosión» sin adjuntarla, te pide que la adjuntes: el editor no genera ni busca imágenes.

**Cambios solo en un tramo.** Si el comentario señala un tramo (arrastrando en la franja), «más brillo», «baja el volumen» o «más rápido» cambian solo ese tramo (ver «Efectos por tramo» en 5).

## 7. Perfiles y memoria

- **Perfil:** el «estilo de la casa» de cada tipo de video (10 incluidos). Al aplicarlo, el proyecto guarda su propia copia.
- **Memoria:** tus preferencias en archivos `.md`. Si corriges lo mismo tres veces, el programa te **propone** una regla; nunca se activa sin tu aprobación.

## 8. Exportar

**Exportar…** → perfil (1080p, vertical, cuadrado, 4K, revisión rápida), **formato** (MP4, MOV, MKV, WebM, GIF animado sin sonido, o solo el audio en WAV, FLAC, MP3 o M4A; el diálogo oculta lo que no aplica a cada uno; «Exportar también en otros formatos» los hace a la vez, y si alguno no es posible no empieza ninguno), **capítulos desde los marcadores** (MP4, MOV y MKV), codificador (CPU para la mejor calidad por tamaño; GPU NVIDIA, Intel Quick Sync o AMD para rapidez: las de Intel y AMD solo aparecen si funcionan en tu equipo), calidad, subtítulos y **sonoridad** (−14, −16 o −23 LUFS; se mide el archivo exportado para comprobarlo). Se escribe en `exports\` con un nombre `.partial` y se renombra al terminar y verificar (duración, dimensiones, pistas, decodificación): nunca queda un archivo a medias con el nombre final. Antes de empezar se comprueba que haya espacio.

**Qué exportar, tamaño, fps y carpeta.**
- **Qué exportar:** todo el montaje, **un tramo** (entrada y salida en HH:MM:SS:FF, con «Cabezal» para tomar la posición actual) o **los clips seleccionados** (el tramo que ocupan, con todas las pistas visibles en él). El archivo empieza exactamente en la entrada, con la imagen y el sonido alineados, y lleva los capítulos y subtítulos de ese tramo.
- **Resolución:** la del perfil, la del proyecto o una personalizada (pares, de 16 a 7680 px). **Fotogramas por segundo:** los del perfil o del proyecto, o 23,976 a 60.
- **Carpeta de destino:** por defecto `exports\`. «Cambiar…» elige otra y se recuerda; «Usar la predeterminada» vuelve a `exports\`. Se comprueba que exista y que se pueda escribir en ella antes de empezar.
- **Tamaño estimado:** con la tasa de bits fijada, o en WAV, MP3 o M4A, se calcula al momento. Con calidad constante, GIF o FLAC depende de la imagen y del sonido: **«Calcular»** exporta tres muestras de 2 s del propio montaje, las mide y da el tamaño con su margen. Es una estimación: si el contenido cambia mucho fuera de las muestras, el archivo puede salirse del margen.

**La ventana va por secciones** (Qué exportar, Formato, Vídeo, Audio, Subtítulos y capítulos, Destino, Avanzado y Resumen) y solo muestra lo que usa el formato elegido. El **Resumen** dice en una línea lo que saldrá. **«Guardar como perfil…»** guarda los ajustes de ahora (formato, códec, tamaño, fps, calidad, tasa de bits y sonoridad, no el tramo ni la carpeta) con un nombre; quedan en «Mis perfiles» y se pueden borrar con «Borrar este perfil». Los de fábrica no se tocan.

**Audio, intermedios y transparencia.** En «Audio» se eligen la frecuencia (44 100 o 48 000 Hz), mono o estéreo y, en AAC, MP3 y Opus, la tasa (64 a 320 kb/s). En MOV, además de H.264 y H.265, están **ProRes, DNxHR y CineForm** para llevar el montaje a otro programa de edición (casi sin pérdida, archivos muy grandes; la calidad elige la variante). Con ProRes o con WebM (VP9) aparece **«Fondo transparente»**: lo que no cubre ningún clip queda transparente (ProRes se guarda como 4444); las transiciones llevan fondo negro. El navegador no reproduce ProRes, DNxHR ni CineForm: ábrelos en tu programa de edición.

**Perfil del equipo.** En **Ayuda → Diagnóstico → Sistema y capacidades**, la tarjeta «Este equipo» dice si tu PC se considera básico, medio o alto y por qué. En un equipo básico (menos de 8 hilos, menos de 12 GB de RAM o sin gráfica dedicada) el editor hace una sola tarea pesada a la vez, crea proxys de 360p y usa por defecto los modelos de IA ligeros. Puedes fijar el perfil a mano en esa misma tarjeta; «Automático» vuelve al detectado.

**Reparto de recursos.** En la misma tarjeta: **tareas pesadas a la vez** (1 a 4), **usar la GPU para la IA** (sí, para transcribir y el modelo de lenguaje; o no, solo CPU y RAM: más lento pero deja la tarjeta libre; exportar con NVENC no cambia), **hilos de CPU para la IA** y **RAM libre para empezar otra tarea pesada** (1,5 GB por defecto). Si falta memoria, la tarea espera en la cola con «Esperando memoria libre…» en vez de fallar. «Automático» vuelve al valor del perfil. **Abajo a la izquierda** siempre ves el uso de CPU, RAM, VRAM (memoria de la gráfica; «—» sin GPU NVIDIA) y disco (espacio ocupado de la unidad de datos); al pasar el ratón, el detalle.

**Formatos y codificadores.** La ventana solo ofrece lo que admite cada formato: el codificador se elige en MP4, MOV y MKV (WebM es siempre VP9; el GIF, el suyo), y los capítulos y la pista de subtítulos solo aparecen donde se guardan. Cada codificador se prueba al arrancar: si alguno no funciona en este equipo, su formato aparece como «no funciona en este equipo» con el motivo. **Si eliges la GPU y falla al codificar, la exportación se repite sola por CPU** y el informe final lo avisa (tarda más, pero el archivo es correcto).

**Exportar por segmentos.** En montajes de más de 90 s con cortes, el video se parte en trozos y cada uno se guarda en una caché. Al volver a exportar solo se recodifican los trozos que cambiaste (cambiar un clip de un montaje de 10 minutos tarda una fracción de la primera exportación; ver [RENDIMIENTO.md](RENDIMIENTO.md)). El resultado es equivalente al de una pasada. Se puede forzar («siempre») o desactivar («nunca») en el diálogo, y la caché se vacía desde ahí mismo.

## 9. Modelos de IA

**Modelos de IA** (barra superior): cada modelo muestra su **tamaño y su licencia** y solo se descarga si lo confirmas. Se pueden desinstalar. Con la GPU (8 GB de VRAM) los modelos se cargan de uno en uno.

**Tutorial de bienvenida.** Aparece la primera vez que abres el editor (6 pasos; Esc lo omite) y se reabre en **Ayuda → Tutorial de bienvenida…**. El último paso es una tabla con cada herramienta de IA, el modelo que necesita y si ya lo tienes; si falta, el más pequeño de su tipo con su tamaño y licencia. No descarga nada: «Abrir Modelos de IA» te lleva al panel.

## 10. Si algo falla

- **Diagnóstico → Fallos y prueba:** el programa **guarda solo cada fallo** (del servicio, de una tarea, de la interfaz, del reproductor de video o de la ventana) en `logs\fallos.jsonl`, con qué ocurrió, dónde, el proyecto, el medio, la tarea y la **causa probable** (por ejemplo «el archivo original no está en su ruta» o «se agotaron las conexiones del navegador»). La pantalla los lista con su detalle.
- **Ejecutar la prueba** comprueba de verdad lo que suele fallar: carpetas, espacio, FFmpeg, GPU (y si otro programa la ocupa), modelos y cada medio del proyecto (existe, no cambió y se decodifica al principio, en medio y al final). Cada fallo trae qué hacer.
- **Guardar informe de diagnóstico (.zip)** junta los fallos, la prueba, el equipo, el registro y un resumen del proyecto (sin su contenido) en `logs\diagnostico-fecha.zip`: es lo que hay que compartir si algo no se resuelve. Puede incluir rutas de tus archivos.
- **Diagnóstico** también muestra las capacidades reales y el estado de cada módulo. Los registros del servicio están en `logs\` (`backend.log`, `fallos.jsonl`).
- Los errores explican qué pasó y qué hacer; los detalles técnicos van al registro.
