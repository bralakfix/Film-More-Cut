// Proceso principal de Electron: ventana, arranque/parada del backend y aislamiento de la UI.
import { app, BrowserWindow, dialog, ipcMain, shell } from 'electron'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { startBackend, type Backend } from './backend'
import { logFailure } from './failureLog'
import { runSceneJob } from './sceneJob'
import { runSelftest } from './selftest'

// Raíz de datos y recursos: la carpeta del proyecto en desarrollo; instalado, la carpeta `vedit` junto al ejecutable
// (ahí viven el Python incluido, FFmpeg, la configuración y, al usarse, tus proyectos, modelos y caché).
const root = app.isPackaged
  ? path.join(path.dirname(process.execPath), 'vedit')
  : path.resolve(__dirname, '..', '..', '..')
// Datos de Electron dentro del proyecto, no en %APPDATA% (sección 6.4).
// Modo exportación de escenas (sin ventana visible ni servicio local): `electron <carpeta> --vedit-scene-job trabajo.json`.
const sceneArg = process.argv.indexOf('--vedit-scene-job')
const sceneJob = sceneArg >= 0 ? process.argv[sceneArg + 1] : null
if (sceneJob) {
  // Rasterizado por software y sin escalado: el mismo dibujo da los mismos píxeles en cualquier equipo.
  app.disableHardwareAcceleration()
  app.commandLine.appendSwitch('force-device-scale-factor', '1')
  app.setPath('userData', path.join(root, 'temp', 'electron-scene'))
  app.setPath('sessionData', path.join(root, 'temp', 'electron-scene', 'session'))
} else {
  app.setPath('userData', path.join(root, 'config', 'electron'))
  app.setPath('sessionData', path.join(root, 'cache', 'electron-session'))
}

// Todo fallo de la ventana queda en logs/fallos.jsonl con su causa probable.
process.on('uncaughtException', (e) => logFailure(root, `${e.name}: ${e.message}`, 'electron.uncaught', e.stack))
process.on('unhandledRejection', (e) => logFailure(root, String(e), 'electron.unhandled_rejection', e instanceof Error ? e.stack : undefined))
app.on('render-process-gone', (_event, contents, details) =>
  logFailure(root, `La ventana se cerró (${details.reason}, código ${details.exitCode})`, 'electron.render_process_gone', contents.getURL()),
)
app.on('child-process-gone', (_event, details) =>
  logFailure(root, `Un proceso de Electron se cerró (${details.type}: ${details.reason}, código ${details.exitCode})`, 'electron.child_process_gone', details.name),
)

let backend: Backend | null = null
const selftestArg = process.argv.indexOf('--vedit-selftest')
const selftest = selftestArg >= 0 ? process.argv[selftestArg + 1] ?? null : null

if (!sceneJob && !selftest && !app.requestSingleInstanceLock()) {
  app.quit()
}

ipcMain.on('vedit:config', (event) => {
  event.returnValue = backend ? { apiBase: backend.apiBase, token: backend.token } : null
})

const MEDIA_EXTENSIONS = [
  'mp4', 'mov', 'mkv', 'avi', 'webm', 'm4v', 'mts', 'm2ts', 'wmv', 'flv',
  'wav', 'mp3', 'aac', 'm4a', 'flac', 'ogg', 'opus', 'wma',
  'png', 'jpg', 'jpeg', 'webp', 'bmp', 'tif', 'tiff', 'gif',
]

ipcMain.handle('vedit:pick-media', async (event) => {
  const win = BrowserWindow.fromWebContents(event.sender)
  const options = {
    title: 'Importar medios',
    properties: ['openFile', 'multiSelections'] as ('openFile' | 'multiSelections')[],
    filters: [
      { name: 'Video, audio e imágenes', extensions: MEDIA_EXTENSIONS },
      { name: 'Todos los archivos', extensions: ['*'] },
    ],
  }
  const result = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options)
  return result.canceled ? [] : result.filePaths
})

// Carpeta donde buscar los medios que faltan (relocalizar).
ipcMain.handle('vedit:pick-folder', async (event) => {
  const win = BrowserWindow.fromWebContents(event.sender)
  const options = { title: 'Buscar los medios que faltan en…', properties: ['openDirectory'] as 'openDirectory'[] }
  const result = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options)
  return result.canceled ? null : result.filePaths[0]
})

// Muestra un archivo exportado en el Explorador; solo si existe y está dentro de la carpeta del proyecto.
ipcMain.handle('vedit:reveal', (_event, target: string) => {
  const resolved = path.resolve(String(target))
  if (resolved.toLowerCase().startsWith((root + path.sep).toLowerCase()) && existsSync(resolved)) {
    shell.showItemInFolder(resolved)
  }
})

ipcMain.handle('vedit:pick-project', async (event) => {
  const win = BrowserWindow.fromWebContents(event.sender)
  const options = {
    title: 'Abrir proyecto',
    defaultPath: path.join(root, 'projects'),
    properties: ['openFile'] as 'openFile'[],
    filters: [{ name: 'Proyecto del editor', extensions: ['vedit'] }],
  }
  const result = win ? await dialog.showOpenDialog(win, options) : await dialog.showOpenDialog(options)
  return result.canceled ? null : result.filePaths[0]
})

async function createWindow() {
  try {
    backend = await startBackend(root)
  } catch (e) {
    logFailure(root, `No se pudo iniciar el servicio local: ${e instanceof Error ? e.message : String(e)}`, 'electron.backend_start', e instanceof Error ? e.stack : undefined)
    dialog.showErrorBox(
      'No se pudo iniciar el servicio local',
      `${e instanceof Error ? e.message : String(e)}\n\nRegistro: ${path.join(root, 'logs')}`,
    )
    app.quit()
    return
  }

  const win = new BrowserWindow({
    width: 1400,
    height: 900,
    backgroundColor: '#121316',
    title: 'Film-More-Cut',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  // La barra de menús en inglés de Electron se oculta: la interfaz tiene la suya en español. Se oculta en vez de quitarla
  // para conservar sus atajos de edición (copiar, cortar, pegar y deshacer en los campos de texto), como hasta ahora.
  win.setMenuBarVisibility(false)

  // Nada de ventanas emergentes ni navegación fuera de la UI; los enlaces externos van al navegador.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://')) void shell.openExternal(url)
    return { action: 'deny' }
  })
  askBeforeClosing(win, backend)
  const uiUrl = process.env.VEDIT_UI_DEV_URL ?? `${backend.apiBase}/`
  win.webContents.on('will-navigate', (event, url) => {
    if (!url.startsWith(uiUrl)) event.preventDefault()
  })

  await win.loadURL(uiUrl)
}

/** Al cerrar la ventana se pregunta antes de salir. El proyecto ya se guarda con cada cambio: «Guardar y salir» hace
 * además una copia de seguridad (la de «Copias automáticas → Copiar ahora»). Con VEDIT_CLOSE_PROMPT=off no pregunta
 * (lo usa la prueba de instalación, que cierra la ventana sin nadie delante). */
function askBeforeClosing(win: BrowserWindow, svc: Backend) {
  if (process.env.VEDIT_CLOSE_PROMPT === 'off') return
  let leaving = false
  const call = async (method: string, route: string) => {
    const res = await fetch(`${svc.apiBase}${route}`, { method, headers: { 'X-Vedit-Token': svc.token } })
    const body = (await res.json().catch(() => null)) as { user_message?: string } | null
    if (!res.ok) throw new Error(body?.user_message ?? `Error ${res.status}`)
    return body
  }
  win.on('close', (event) => {
    if (leaving) return
    event.preventDefault()
    void (async () => {
      let open = false
      let active = 0
      try {
        open = !!((await call('GET', '/api/autosave')) as { folder?: string | null } | null)?.folder
        const jobs = (await call('GET', '/api/jobs')) as { jobs?: { status: string }[] } | null
        active = (jobs?.jobs ?? []).filter((j) => ['queued', 'running', 'cancelling'].includes(j.status)).length
      } catch {
        // Sin respuesta del servicio: se pregunta igual, sin los detalles.
      }
      const detail = [
        open ? 'Tus cambios ya se guardan en el proyecto al hacerlos. «Guardar y salir» guarda además una copia de seguridad del proyecto.' : 'No hay ningún proyecto abierto.',
        active ? `Hay ${active} tarea${active === 1 ? '' : 's'} en marcha o en cola (exportaciones, transcripciones…): se detendrá${active === 1 ? '' : 'n'} al cerrar.` : '',
      ].filter(Boolean).join('\n\n')
      const { response } = await dialog.showMessageBox(win, {
        type: 'warning',
        title: 'Cerrar Film-More-Cut',
        message: '¿Estás seguro de que deseas cerrar sin guardar?',
        detail,
        buttons: ['Guardar y salir', 'Estoy seguro', 'Cancelar'],
        defaultId: 0,
        cancelId: 2,
        noLink: true,
      })
      if (response === 2) return
      if (response === 0 && open) {
        try {
          await call('POST', '/api/autosave/now')
        } catch (e) {
          const again = await dialog.showMessageBox(win, {
            type: 'error',
            title: 'No se pudo guardar la copia',
            message: 'No se pudo guardar la copia de seguridad del proyecto.',
            detail: `${e instanceof Error ? e.message : String(e)}\n\nLos cambios hechos hasta ahora sí están en el proyecto.`,
            buttons: ['Salir igualmente', 'Cancelar'],
            defaultId: 1,
            cancelId: 1,
            noLink: true,
          })
          if (again.response !== 0) return
        }
      }
      leaving = true
      win.close()
    })()
  })
}

// Prueba de instalación (`--vedit-selftest`): arranca el servicio, comprueba que responde y que FFmpeg exporta un video,
// escribe el resultado en JSON y sale. No abre ventanas.
if (selftest) {
  void app.whenReady().then(async () => {
    app.exit(await runSelftest(root, selftest))
  })
} else if (sceneJob) {
  void app.whenReady().then(async () => {
    let code = 1
    try {
      code = await runSceneJob(sceneJob)
    } catch (e) {
      console.error(e)
    }
    app.exit(code)
  })
} else {
  app.whenReady().then(createWindow)
  app.on('window-all-closed', () => app.quit())
}
app.on('before-quit', () => backend?.stop())
