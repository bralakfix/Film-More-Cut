# Instalación

Hay dos formas de tener el editor: **el instalador** (para usarlo) y **el entorno de desarrollo** (para modificarlo). Los dos funcionan sin conexión una vez instalados.

## Requisitos

| | Mínimo | Recomendado |
|---|---|---|
| Sistema | Windows 10 (64 bits) | Windows 10 u 11 |
| Memoria | 8 GB | 16 GB (con la edición asistida por IA en CPU, el modelo de lenguaje pesa varios GB) |
| Disco | 3,1 GB para el programa + los modelos que descargues + espacio para proyectos y exportaciones | SSD; el programa recomienda D: o similar, no C: |
| GPU | Opcional | NVIDIA (GTX 1000 o posterior, 8 GB de VRAM) con un controlador reciente: Whisper y el modelo de lenguaje van más rápido y la exportación puede usar NVENC |
| Red | No hace falta para usarlo | Solo para descargar modelos (una vez, con tu confirmación) |

## Con el instalador

**Sin instalar (ejecutable directo):** la versión portátil no se publica por ahora; se instala con el instalador de la sección Releases.

**Con instalador:**

1. Ejecuta **`Film-More-Cut-0.19.1-instalador.exe`** (268 MB; ocupa ~1,1 GB instalado). Windows SmartScreen puede decir «Windows protegió su PC»: el instalador **no está firmado digitalmente** (la firma exige un certificado de pago). Elige «Más información → Ejecutar de todas formas». Está hecho con este proyecto; puedes comprobar su contenido en `build\stage\`.
2. En la pantalla de carpeta, elige dónde instalar. Si existe la unidad D:, propone **`D:\Film-More-Cut`** (el programa guarda ahí proyectos, caché y modelos, y C: suele tener poco espacio). **No se instala nada en C: salvo los accesos directos del menú Inicio y el registro de desinstalación** (unos KB). No pide permisos de administrador (instalación por usuario).
3. Abre **Film-More-Cut** desde el escritorio o el menú Inicio. La primera vez tarda unos segundos en arrancar el servicio local.
4. (Opcional) Descarga modelos desde **Modelos de IA**. La tabla de abajo muestra el tamaño y la licencia **antes** de descargar; cada descarga pide tu confirmación.

### Qué hay dentro de la carpeta de instalación

```
Film-More-Cut\
  Film-More-Cut.exe            la aplicación (Electron)
  vedit\                   todo lo del editor; aquí también se guardan TUS datos
    runtime\               Python 3.12 y sus paquetes (sin las bibliotecas CUDA de NVIDIA: se descargan aparte)
    tools\ffmpeg\          FFmpeg y ffprobe
    config\  schemas\  assets\  plugins\  docs\
    projects\  exports\  models\  cache\  backups\  memory\  logs\   (se crean al usarlo)
```

Tus datos (proyectos, exportaciones, modelos, memoria de estilo, copias de seguridad, caché, tus perfiles, estilos y plugins) viven **dentro de `vedit\`**. Para hacer una copia de seguridad, copia `projects\`, `memory\` y `config\*\user\` (los modelos se pueden volver a descargar).

### Modelos de IA (no vienen en el instalador)

| Modelo | Para qué | Descarga | Licencia |
|---|---|---|---|
| Whisper small | Subtítulos (rápido) | 464 MB | MIT |
| Whisper large-v3-turbo | Subtítulos (mejor calidad) | 1,5 GB | MIT |
| Qwen3-4B Q4 | Edición asistida y comentarios (equipos justos) | 2,3 GB | Apache-2.0 |
| Qwen3-8B Q4 | Edición asistida y comentarios (recomendado con GPU de 8 GB) | 4,7 GB | Apache-2.0 |
| llama.cpp (CUDA 12.4) | El servidor que ejecuta el modelo de lenguaje | 628 MB | MIT + DLL de CUDA (NVIDIA) |
| llama.cpp (CPU y Vulkan) | El mismo servidor sin CUDA, para equipos sin NVIDIA | 31 MB | MIT |
| Qwen3-1.7B Q4 | Edición asistida y comentarios en equipos sin NVIDIA o básicos (más limitado; no sirve para revisar ortografía) | 1,1 GB | Apache-2.0 |
| Bibliotecas de NVIDIA para la GPU (cuBLAS, cuDNN, NVRTC) | Transcribir con una tarjeta NVIDIA (sin ellas, por CPU). La app las ofrece si detecta una NVIDIA | 1,37 GB (unos 2 GB instaladas) | Propietaria de NVIDIA |

### Actualizar

Ejecuta el instalador nuevo sobre la instalación existente (misma carpeta): se reemplaza el programa y **se conservan tus datos**.

### Desinstalar

«Configuración → Aplicaciones» o `Uninstall Film-More-Cut.exe`. Quita el programa; **no borra** `vedit\projects`, `exports`, `models`, `memory`, `backups`, `cache` ni tus ajustes. Si ya no los quieres, borra a mano la carpeta.

### Comprobar que lo instalado funciona

```powershell
& "D:\Film-More-Cut\Film-More-Cut.exe" --vedit-selftest informe.json
```

Arranca el servicio, comprueba que sirve la interfaz, crea un video de prueba con FFmpeg, lo importa, lo exporta, sigue un objeto con OpenCV y exporta otro con un gráfico (el renderizador de Electron). Escribe `informe.json` con cada paso y sale con código 0 si todo está bien. No abre ventanas.

## Entorno de desarrollo (desde el repositorio)

Todo se instala dentro de la carpeta del proyecto (`tools\`, `.venv\`, `node_modules\`, `cache\`), sin tocar C:.

```powershell
.\scripts\setup.ps1      # herramientas + dependencias + compilación (una vez, ~1,3 GB)
.\scripts\test.ps1       # todas las pruebas
.\scripts\dev.ps1        # abre la aplicación (Electron)
.\scripts\package.ps1    # construye el instalador en build\installer\
.\scripts\test_installer.ps1   # lo prueba «en limpio»
```

npm no ejecuta los scripts de instalación de las dependencias (`.npmrc`: `ignore-scripts=true`; motivo en [AUDITORIA_DEPENDENCIAS.md](AUDITORIA_DEPENDENCIAS.md)). Tras un `npm install` o `npm ci` hecho a mano, instala el binario de Electron con `node node_modules\electron\install.js` (lo toma de `cache\electron` si ya está; `setup.ps1` lo hace solo).

## Problemas frecuentes

| Síntoma | Qué hacer |
|---|---|
| «No se pudo iniciar el servicio local» | Mira `vedit\logs\desktop-backend.out.log`. Suele ser un antivirus que bloquea `runtime\python\python.exe`: añade la carpeta de instalación a las excepciones. |
| La exportación no ofrece NVENC | Actualiza el controlador de NVIDIA; **Diagnóstico** muestra qué codificadores probó de verdad. |
| «Falta el renderizador de gráficos» | Reinstala: la exportación con gráficos usa el propio ejecutable de la app. |
| Poco espacio en D: | Vacía la caché de exportación (diálogo Exportar) y borra modelos que no uses (Modelos de IA). |
| SmartScreen avisa del instalador | Es normal (no está firmado). Ver el paso 1. |
