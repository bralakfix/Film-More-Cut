// Puente de la página de exportación offscreen de escenas (ver sceneJob.ts).
import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('sceneJob', {
  getJob: () => ipcRenderer.invoke('scene:get-job'),
  readFile: (file: string) => ipcRenderer.invoke('scene:read-file', file),
  saveFrame: (index: number, png: ArrayBuffer) => ipcRenderer.invoke('scene:save-frame', index, png),
  done: (error?: string, report?: unknown) => ipcRenderer.send('scene:done', error, report),
})
