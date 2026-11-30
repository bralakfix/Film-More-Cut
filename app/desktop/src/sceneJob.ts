// Exportación offscreen de escenas: una ventana oculta carga la página de dibujo, que dibuja los fotogramas con el mismo
// código que la vista previa. Este proceso solo le da el trabajo, le deja leer las fuentes y las imágenes de la escena y
// guarda los PNG que devuelve. No se arranca el servicio local ni se abre red.
import { BrowserWindow, ipcMain } from 'electron'
import { readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'

interface Job {
  width: number
  height: number
  times: number[]
  assets: Record<string, string>
  out: string
  fonts: string
}

const norm = (p: string): string => path.resolve(p).toLowerCase()

export async function runSceneJob(jobPath: string): Promise<number> {
  const job = JSON.parse(readFileSync(jobPath, 'utf8')) as Job
  const files = new Set(Object.values(job.assets).map(norm))
  const fontsDir = norm(job.fonts) + path.sep

  ipcMain.handle('scene:get-job', () => job)
  ipcMain.handle('scene:read-file', (_event, file: string) => {
    const target = norm(String(file))
    if (!files.has(target) && !target.startsWith(fontsDir)) throw new Error(`Archivo no permitido: ${file}`)
    return readFileSync(file)
  })
  ipcMain.handle('scene:save-frame', (_event, index: number, png: ArrayBuffer) => {
    writeFileSync(path.join(job.out, `frame_${String(index).padStart(6, '0')}.png`), Buffer.from(png))
  })
  const finished = new Promise<string | undefined>((resolve) =>
    ipcMain.once('scene:done', (_e, error?: string, report?: unknown) => {
      if (report) writeFileSync(path.join(job.out, 'report.json'), JSON.stringify(report))
      resolve(error)
    }),
  )

  const win = new BrowserWindow({
    show: false,
    width: 320,
    height: 240,
    webPreferences: {
      preload: path.join(__dirname, 'scenePreload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false,
    },
  })
  win.webContents.on('render-process-gone', (_e, details) => ipcMain.emit('scene:done', {}, `El proceso de dibujo terminó: ${details.reason}`))
  await win.loadFile(path.join(__dirname, '..', 'scene-render.html'))
  const error = await finished
  win.destroy()
  if (error) {
    console.error(error)
    return 1
  }
  return 0
}
