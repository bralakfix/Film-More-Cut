# Auditoría de la cadena de suministro de dependencias

Fecha: 2026-10-24 · Commit auditado: `e2ee3b0` · Herramienta: Skill `supply-chain-risk-auditor` (Trail of Bits), con red, sin `gh` autenticado. Informes originales (en inglés, sin editar): auditorias/dependencias-2026-10-24/.

## Resumen
- **No se conoce ningún aviso de seguridad** que afecte a los **428 paquetes publicados** de `package-lock.json` y `uv.lock` (433 entradas en total), comprobados en OSV con la versión que fija el proyecto.
- **No se conoce ningún aviso** en las 30 dependencias directas de los cinco componentes (`app/ui`, `app/desktop`, `engine`, `ai`, `backend`), comprobadas con la versión del lockfile. Ninguna está obsoleta, retirada ni con el repositorio archivado entre las que se pudieron evaluar.
- **Única dependencia señalada que llega al programa:** `jassub` 2.5.23 (subtítulos). Tiene **una sola persona con permiso para publicar** (`thaunknown`), que también publica su dependencia `lfa-ponyfill`.
- **Paquetes que ejecutan un script al instalarse:** 3 de 394 entradas npm. Ninguno de PyPI: los 62 se instalan desde ruedas precompiladas. Uno de los tres, `lfa-ponyfill`, **se conecta a Google Fonts durante `npm install`**. En la app ese acceso a Internet está desactivado y bloqueado (detalle abajo).
- **Cobertura incompleta:** GitHub limitó las peticiones sin autenticar (60/hora), así que el estado del repositorio de `fastapi`, `uvicorn` y `websockets` **no se evaluó**.

## Medido por la herramienta

### Avisos de seguridad (OSV)
| Ámbito | Paquetes | Versión comprobada | Avisos |
|---|---|---|---|
| Árbol completo (`package-lock.json` + `uv.lock`) | 428 publicados (433 entradas; 5 directas aparte) | La del lockfile | 0 |
| Directas de `app/ui` | 10 (npm) | La del lockfile | 0 |
| Directas de `app/desktop` | 4 (npm) | La del lockfile | 0 |
| Directas de `engine` | 4 (PyPI) | La del lockfile | 0 |
| Directas de `ai` | 7 (6 en PyPI) | La del lockfile | 0 |
| Directas de `backend` | 5 (3 en PyPI) | La del lockfile | 0 |

`vedit-ai`, `vedit-engine` y `vedit-backend` salen como «no establecido» porque son los paquetes propios del proyecto: no existen en PyPI y uv los resuelve del propio espacio de trabajo.

### Hallazgos por dependencia (versiones del lockfile)
| Dependencia | Versión | ¿Va en el programa? | Descargas/semana | Hallazgo |
|---|---|---|---|---|
| `jassub` | 2.5.23 | **Sí** (`app/ui`) | 19 532 | Un solo publicador humano (`thaunknown`) |
| `lucide-react` | 1.57.0 | **Sí** (`app/ui`, iconos) | — | Añadida el 2026-10-29 (rediseño de la interfaz, fase 1). ISC, sin scripts de instalación, sin dependencias. Un solo publicador en npm (`ericfennis`). Versión fijada con 15 días de antigüedad (la 1.64.0 era del mismo día); solo se empaquetan los iconos importados |
| `@types/react` | 18.3.31 | No (compilación) | 112 703 929 | Un solo publicador (`types`) |
| `@types/react-dom` | 18.3.7 | No | 96 961 133 | Un solo publicador (`types`) |
| `@types/node` | 26.6.5 | No (`app/desktop`) | 296 109 529 | Un solo publicador (`types`) |
| `json-schema-to-typescript` | 16.0.0 | No | 2 675 882 | Un solo publicador (`bcherny`) |
| `vite` | 8.3.4 | No | 127 196 570 | Scorecard Binary-Artifacts 1/10 (binarios en su repositorio) |
| `electron-builder` | 26.15.3 | No | 3 760 087 | Scorecard Binary-Artifacts 9/10 |

Sin hallazgos: `react`/`react-dom` 18.3.1, `electron` 44.9.2, `typescript` 7.0.2, `@vitejs/plugin-react` 6.1.2, `vitest` 5.0.5, `jsonschema` 4.26.0, `numpy` 2.5.4, `psutil` 7.2.2, `referencing` 0.37.0, `faster-whisper` 1.2.1, `nvidia-cublas-cu12` 12.9.2.10, `nvidia-cudnn-cu12` 9.27.0.42, `opencv-contrib-python-headless` 4.14.0.94, `sherpa-onnx`/`sherpa-onnx-core` 1.13.8, `fastapi` 0.156.4, `uvicorn` 0.54.0, `websockets` 17.3. «Sin hallazgos» significa *sin hallazgos en lo que se pudo evaluar*; ver la cobertura.

### Lo que no se pudo evaluar
- **Repositorio archivado y actividad** de `fastapi`, `uvicorn` y `websockets`: GitHub limitó las peticiones. De `nvidia-cublas-cu12` y `nvidia-cudnn-cu12`: no publican repositorio de código.
- **OpenSSF Scorecard** no tiene informe de `faster-whisper`, `sherpa-onnx`, `sherpa-onnx-core`, `hypothesis`, `import-linter` ni `ruff`.
- **En PyPI son estructuralmente no evaluables:** quién puede publicar (PyPI no lo expone), descargas (contadores desactivados) y procedencia de la publicación.
- En Windows la herramienta no puede comprobar el dueño de su caché (`cache\supply-chain`); lo avisa en cada informe.

## Comprobado aparte (lectura de lockfiles y código)
- **PyPI:** los 62 paquetes de registro de `uv.lock` tienen rueda para Windows x64 o universal. Ninguno se compila desde código fuente, así que ninguno ejecuta código al instalarse.
- **npm:** 3 de 394 entradas tienen script de instalación (`hasInstallScript`):

  | Paquete | Lo trae | Script | Valoración |
  |---|---|---|---|
  | `lfa-ponyfill` 1.1.1 (MIT) | `jassub` (va en el programa) | `postinstall: node ./updateFontList.js`: descarga `https://fonts.google.com/metadata/fonts` y reescribe su `fonts.json` | No malicioso, pero ejecuta código con red en cada `npm install`/`npm ci` y deja el paquete distinto del publicado (la suma de integridad del lockfile no cubre ese cambio). Mismo publicador que `jassub` |
  | `electron-winstaller` 5.4.0 (MIT) | `electron-builder-squirrel-windows` (compilación) | `install: node ./script/select-7z-arch.js` | Solo sirve para instaladores Squirrel; este proyecto genera **NSIS** |
  | `fsevents` 2.3.3 (MIT) | `vite` (compilación, opcional) | — | Solo macOS: no se instala en Windows |

- **jassub en ejecución:** su *worker* puede descargar tipografías de `fonts.googleapis.com` (`queryRemoteFonts`), salvo que se desactive. En el editor está desactivado por dos vías:
  - `app/ui/src/render/subtitleOverlay.ts:53` crea jassub con `queryFonts: false`, y el *worker* termina antes de consultar nada (`node_modules/jassub/dist/worker/worker.js:196`).
  - La política de seguridad de `app/ui/index.html:7` limita `connect-src` a `'self'` y `127.0.0.1`.

  Comprobado leyendo el código, **no** con una captura de tráfico. No existe una prueba automática que impida quitar `queryFonts: false` por error.

## Recomendaciones (valoración, no medición)
1. **Instalar sin scripts — APLICADA (2026-10-24).** `.npmrc` del proyecto con `ignore-scripts=true`; `npm config get ignore-scripts` → `true`.
   - `npm ci` reinstaló 350 paquetes sin ejecutar ningún script, con «found 0 vulnerabilities».
   - El `fonts.json` de `lfa-ponyfill` volvió a ser el publicado (huella `0AA4E615…` → `ED40F028…`): su script ya no se ejecutó.
   - Electron 44 no tiene script de instalación. Su binario lo instala `scripts\setup.ps1` llamando a `node_modules\electron\install.js` (desde `cache\electron`, sin descargar de nuevo).
   - Verificación: ver «Verificación de los cambios».
2. **Proteger `queryFonts: false` con una prueba — APLICADA.** `tests/ui/offline.test.ts` (3 pruebas): jassub se crea con `queryFonts: false` (también con llamadas simultáneas) y la CSP de `app/ui/index.html` no admite orígenes remotos ni `*`. Comprobado que fallan si se cambia a `queryFonts: 'local'` o se añade `https://fonts.googleapis.com` a `connect-src`.
3. **jassub y lfa-ponyfill:** mantener las versiones fijadas en el lockfile (ya lo están) y revisar el diff de ambos paquetes antes de cada actualización, porque dependen de una sola persona.
4. **Completar la cobertura:** repetir la auditoría cuando se renueve el límite de GitHub (la caché evita repetir lo ya obtenido), o con `gh` autenticado, que exige instalar `gh` e iniciar sesión tú mismo.

## Verificación de los cambios (2026-10-24)
- **`.\scripts\test.ps1`:** pytest 798 en verde (8 min 49 s), import-linter y ruff en verde, Vitest 129 en verde (incluidas las 3 de `offline.test.ts`).
  - La comprobación de tipos falló una vez: la prueba nueva importaba `node:fs`, y la interfaz no usa los tipos de Node. Se cambió a la importación `?raw` de Vite y `npm test` (Vitest + tipos) pasó.
- **`.\scripts\package.ps1`** generó el instalador 0.12.0 con los paquetes instalados sin scripts (6,6 min; el espacio de `C:` no varió de forma apreciable).
- **`.\scripts\test_installer.ps1`** con ese instalador: **todo OK**. Instalación en 80 s, autoprueba con 9 comprobaciones (servicio, interfaz, FFmpeg, exportación, OpenCV, gráficos con Electron, registro de fallos), ventana, cierre sin procesos y desinstalación que conserva los datos.
- **Fallo encontrado al verificar:** `package.ps1` y `test_installer.ps1` tomaban el **primer** instalador por orden alfabético (`0.10.0` va antes que `0.12.0`). La primera prueba en limpio de hoy probó por error el instalador 0.10.0. Ahora ambos toman el más reciente y el script indica qué instalador prueba.

## Cómo se repite
Con `. .\scripts\env.ps1`:
- **Raíz** (árbol completo, con avisos a la versión exacta): `& .\.venv\Scripts\python.exe .claude\skills\supply-chain-risk-auditor\scripts\collect.py . --json temp\sca\findings.json --cache cache\supply-chain`.
- **Cada componente:** copiar su manifiesto y el lockfile de la raíz (`package-lock.json` para `app\ui` y `app\desktop`, `uv.lock` para `engine`, `ai` y `backend`) a `temp\sca\proj\<componente>\` y auditar esa carpeta. Sin el lockfile la herramienta compara **la última versión publicada** (React 19 en vez de 18, por ejemplo), no la del proyecto.
- Informe legible: `render.py <findings.json> --out <informe.md>`.

Datos enviados: nombres y versiones de las dependencias a api.osv.dev, registry.npmjs.org, api.npmjs.org, pypi.org, api.deps.dev, api.github.com y api.scorecard.dev. No se envió código ni ninguna otra información del proyecto.
