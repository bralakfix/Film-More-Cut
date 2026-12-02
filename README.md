# Film-More-Cut

**Film-More-Cut** (antes llamado «Editor IA») es un **editor de vídeo de escritorio para Windows con inteligencia artificial local.** Transcribe, subtitula, traduce y propone cortes con modelos que se ejecutan en tu equipo. Sin cuentas, sin nube, sin suscripciones y sin marca de agua.

**Versión de la prueba piloto:** 0.19.1 (2026-11-30) · **Estado:** beta, probada en un solo equipo · **Licencia:** [GPL-3.0](LICENSE)

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-apoyar-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/bralakfixcw)

> **Prueba piloto.** Es un proyecto personal en desarrollo. Todo lo que se describe aquí está implementado y tiene pruebas automáticas, pero solo se ha probado a fondo en un equipo: Windows 10, Ryzen 5 2600, GTX 1080 de 8 GB y 16 GB de RAM. Puede tener fallos. Si encuentras uno, abre un *issue*.

## Qué busca el proyecto

Que cualquiera pueda editar vídeo con ayuda de la inteligencia artificial **sin pagar suscripciones, sin crear cuentas y sin subir sus vídeos a internet**.

Los editores comerciales con IA suelen procesar tus vídeos en sus servidores, cobrar por créditos o poner una marca de agua si no pagas. Film-More-Cut hace lo contrario:
- **todo en tu equipo:** la transcripción, los subtítulos, la traducción, los cortes sugeridos y el reconocimiento de voces usan modelos locales;
- **gratis y abierto:** código bajo GPL-3.0, sin funciones bloqueadas detrás de un pago;
- **honesto:** solo se anuncian funciones que funcionan y tienen pruebas; lo que falta o es aproximado se dice;
- **en español:** interfaz, documentación y modelos pensados para trabajar en español, y también en otros idiomas.

## Para quién es

- **Creadores de contenido**: YouTube, Shorts, Reels, TikTok, podcasts, *streams* y partidas con amigos. Quienes graban mucho y necesitan subtitular, quitar silencios y muletillas, o sacar momentos destacados rápido.
- **Quienes cuidan su privacidad** o trabajan con material que no puede salir de su equipo.
- **Quienes no pueden o no quieren pagar** una suscripción mensual por funciones de IA.
- **Equipos modestos:** está pensado para funcionar también sin tarjeta NVIDIA, aunque con una va mucho más rápido. De momento, en equipos básicos solo se ha medido simulándolos en el equipo de desarrollo.
- **Curiosos y desarrolladores** que quieran ver cómo se construye un editor con IA local: el código está documentado y tiene unas 1 900 pruebas.

## Qué puedes esperar de esta prueba piloto

- **Sí:** un editor completo para montar, subtitular, corregir color y audio, y exportar, con las funciones de IA de la tabla de abajo.
- **Sí:** que tus proyectos se guarden en tu equipo y que puedas deshacer cualquier cambio, también los de la IA.
- **No todavía:** la estabilidad de un programa comercial. Es beta y solo se ha probado a fondo en un equipo.
- **No todavía:** macOS ni Linux, ni un instalador firmado.
- **Lo que más ayuda ahora:** que lo pruebes en tu equipo y cuentes en un *issue* qué funciona y qué no. Indica tu procesador, tu tarjeta gráfica y tu memoria.

## Vistazo

![Subtítulos transcritos en local](media/capturas/05_subtitulos_transcritos.png)

Capturas del programa real (versión 0.17.3, cuando aún se llamaba «Editor IA») con medios sintéticos. Detalles en [media/README.md](media/README.md). Un vídeo de presentación con el nombre y la interfaz nuevos llegará en una próxima actualización.

## Qué hace

| Área | Funciones |
|---|---|
| **Montaje** | Línea de tiempo multipista, recortar, dividir, mover, insertar y sobrescribir, grupos, clips compuestos (secuencias anidadas), marcadores, selección múltiple y con recuadro, deshacer y rehacer de todo |
| **Subtítulos** | Transcripción local con Whisper (GPU o CPU), estilos con vista previa, corrección, traducción con un modelo de lenguaje local, cortar el vídeo editando el texto |
| **Edición con IA** | Detecta pausas, muletillas, repeticiones y falsos arranques, y propone cortes que revisas antes de aplicar. Momentos destacados. Comentarios en lenguaje natural («aquí sobra esto») que se convierten en cambios con vista previa |
| **Voces** | Separación de hablantes y reconocimiento de voces guardadas (CAM++), todo en local |
| **Audio** | Sonoridad EBU R128, reducción de ruido (también por modelo, DeepFilterNet), ducking, velocidad con tono conservado |
| **Imagen** | Color con ruedas y curvas, LUT 3D, igualar color entre clips, máscaras, pantalla verde, reencuadre por caras, estabilizar, keyframes con curvas Bézier |
| **Biblioteca de recursos** (nuevo en 0.19.0) | Pestañas de medios, audio, texto, stickers, efectos, transiciones, filtros y animaciones, con tarjetas animadas, búsqueda y arrastrar a la línea de tiempo |
| **Animaciones** (nuevo en 0.19.0) | 27 animaciones de entrada, salida y bucle para clips de vídeo e imagen, que se ven igual en el visor y en la exportación |
| **Exportación** | MP4, MOV, WebM, ProRes, DNxHR, MP3 y más; codificación por GPU (NVENC, Quick Sync, AMF) con vuelta a CPU si falla |
| **Plugins** | Efectos, transiciones y plantillas de gráficos declarativos, con permisos |

**No hace (todavía):** generar vídeo o imágenes con IA, texto a voz, clonar voces, quitar el fondo con IA, ni animar títulos con presets. Solo funciona en Windows.

## Capturas

| | |
|---|---|
| ![Inicio](media/capturas/01_inicio.png) | ![Línea de tiempo](media/capturas/04_linea_tiempo_multipista.png) |
| ![Propuestas de la IA](media/capturas/11_edicion_ia_propuestas.png) | ![Cortes aplicados](media/capturas/14_cortes_ia_aplicados_46s_a_34s.png) |
| ![Título animado](media/capturas/17_titulo_animado_caja_cinetica.png) | ![Exportación verificada](media/capturas/22_exportacion_verificada_lufs.png) |

Las capturas son de la versión 0.17.3, anterior a la biblioteca nueva. Hay más en [media/capturas](media/capturas).

## Probarlo

### Con el instalador (recomendado)

Descarga `Film-More-Cut-0.19.1-instalador.exe` desde la sección **Releases** de este repositorio.

- El instalador no está firmado: Windows SmartScreen avisará. Pulsa «Más información» › «Ejecutar de todas formas».
- Comprueba el SHA-256 que aparece en las notas de la versión.
- Los modelos de IA no van en el instalador. El programa los descarga cuando los necesitas, desde «Modelos», diciéndote antes su tamaño y su licencia.

### Desde el código

> Compilar en otro equipo **todavía no se ha probado de principio a fin**. La forma recomendada de probarlo es el instalador.

Requisitos: Windows 10 u 11 de 64 bits, PowerShell y unos 10 GB libres en el disco donde esté la carpeta. Todo se instala dentro de ella (`tools\`, `.venv\`, `node_modules\`, `cache\`).

1. **Los binarios de FFmpeg no están en el repositorio.** El editor usa una compilación propia: su receta está en [`ffmpeg-compilacion/`](ffmpeg-compilacion/README.md) y su fuente completa, en la Release. Además, `fetch-tools.ps1` se detiene si no encuentra FFmpeg. Antes de seguir, pon un FFmpeg 8.x para Windows de 64 bits (por ejemplo, la compilación GPL de [BtbN](https://github.com/BtbN/FFmpeg-Builds/releases)) de modo que queden `tools\ffmpeg\bin\ffmpeg.exe` y `tools\ffmpeg\bin\ffprobe.exe`. Así el script solo lo comprueba y sigue.
2. Después:

```powershell
.\scripts\setup.ps1      # Python, Node, Git, dependencias y compilación (una vez, ~1,3 GB)
.\scripts\test.ps1       # todas las pruebas
.\scripts\dev.ps1        # abre la aplicación (Electron)
```

Más opciones en [docs/INSTALACION.md](docs/INSTALACION.md) y la guía en [docs/GUIA_DE_USO.md](docs/GUIA_DE_USO.md).

## Cómo está hecho

| Carpeta | Contenido |
|---|---|
| `app\ui` | Interfaz React + TypeScript |
| `app\desktop` | Electron: arranca y detiene el servicio local |
| `engine\src\vedit_core` | Contratos: base temporal, esquemas y capacidades |
| `engine\src\vedit_engine` | Motor audiovisual sobre FFmpeg |
| `ai\src\vedit_ai` | IA local (Whisper, modelo de lenguaje con llama.cpp, voces, visión) |
| `backend\src\vedit_backend` | Servicio local (FastAPI) y plugins |
| `schemas` | JSON Schema: fuente única de los contratos |
| `plugins`, `config`, `assets` | Efectos, transiciones, plantillas, presets y recursos |
| `docs` | Guía de uso, instalación, decisiones de diseño (ADR), plugins, rendimiento y licencias |
| `tests` | Unas 1 550 pruebas en Python y 390 de la interfaz (Vitest) |

Las decisiones de diseño están en [docs/adr](docs/adr).

## Privacidad

Todo se procesa en tu equipo. El programa solo usa la red para descargar los modelos que tú elijas. No hay telemetría ni cuentas.

## Licencia y software de terceros

- El código de este repositorio se publica con la licencia **GNU GPL v3** ([LICENSE](LICENSE)), **sin garantía alguna** (GPL v3 §15–§16).
- **Los binarios de FFmpeg no están en este repositorio.** El instalador lleva una compilación propia de FFmpeg con licencia GPL v3, junto con su texto de licencia, la GCC Runtime Library Exception v3.1 y los avisos de sus bibliotecas. Su Fuente Correspondiente completa se publica en la misma Release de GitHub (GPL v3 §6 d). Los scripts y la configuración con que se compiló están en [`ffmpeg-compilacion/`](ffmpeg-compilacion/README.md). Las demás copias de FFmpeg que llegan con las dependencias (PyAV, OpenCV y Electron) se detallan en [docs/LICENCIAS.md](docs/LICENCIAS.md#otras-copias-de-ffmpeg-en-el-instalador).
- Los modelos de IA (Whisper, Qwen3, CAM++, DeepFilterNet, YuNet…) tienen licencias propias. El programa las muestra antes de descargarlos.
- El inventario completo está en [docs/LICENCIAS.md](docs/LICENCIAS.md) y [docs/licencias-inventario.md](docs/licencias-inventario.md), y los textos completos de las fuentes tipográficas en [assets/fonts/](assets/fonts).
- **No afiliación:** Film-More-Cut es un proyecto independiente y no está afiliado, patrocinado ni respaldado por ninguna marca o editor comercial de terceros.

## Próximas actualizaciones

Es lo previsto, sin fechas ni promesas. El orden puede cambiar según lo que cuenten quienes lo prueben.

- **Pestaña «Animación» en el inspector,** para elegir y ajustar las animaciones de un clip sin arrastrarlas.
- **Recursos con licencia abierta en la biblioteca:** fuentes, efectos de sonido, música y stickers. Ya están investigados y se añadirán con su licencia visible.
- **Animaciones para títulos y stickers,** que ahora solo tienen los clips de vídeo e imagen.
- **Más equipos probados:** gráficas Intel y AMD, y equipos básicos de 4 núcleos y 8 GB de RAM.
- **Compilar desde el código en cualquier equipo** sin pasos manuales, y un instalador firmado.
- **En estudio**, siempre con modelos locales y sin servicios de pago: quitar el fondo y texto a voz.

## Apoyar el proyecto

Film-More-Cut se hace en el tiempo libre y es gratis. **Las próximas actualizaciones dependen en buena parte del apoyo de quienes lo usan.** Si te resulta útil, puedes invitarme a un café:

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-apoyar-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/bralakfixcw)

☕ **https://buymeacoffee.com/bralakfixcw**

Cada aportación ayuda a dedicar más horas a las próximas versiones y a probarlo en más equipos. También ayuda mucho, y no cuesta nada, darle una ⭐ al repositorio, compartirlo y abrir *issues* con lo que encuentres.

## Créditos

- **Idea, dirección, decisiones y pruebas de uso real:** bralakfix, autor del proyecto.
- **Claude** (Anthropic), a través de **Claude Code**: la mayor parte del diseño técnico, el código, las pruebas automáticas y la documentación. También revisa e integra el trabajo de Antigravity.
- **Antigravity** (Google): tareas concretas en su propia rama, revisadas antes de integrarlas. Entre ellas, presets de texto y stickers, pruebas de efectos frente a la exportación, detección del equipo, mediciones de rendimiento, revisiones de accesibilidad y de la interfaz, las vistas previas animadas de la biblioteca, las animaciones de la interfaz, 24 de las animaciones de clip y la investigación de recursos con licencia abierta.
- **Software libre** sobre el que se construye: FFmpeg, Whisper (faster-whisper y CTranslate2), llama.cpp y Qwen3, pyannote y CAM++ (3D-Speaker), DeepFilterNet, OpenCV y YuNet, Electron, React, Vite, FastAPI, NumPy y muchas más bibliotecas. También las fuentes tipográficas de Google Fonts y de sus autores. La lista completa, con sus licencias, está en [docs/LICENCIAS.md](docs/LICENCIAS.md) y [docs/licencias-inventario.md](docs/licencias-inventario.md).

## Contribuir y seguridad

- [CONTRIBUTING.md](CONTRIBUTING.md): por ahora, solo se aceptan *issues*.
- [SECURITY.md](SECURITY.md): cómo informar de un problema de seguridad.
