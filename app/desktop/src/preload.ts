// Puente mínimo hacia la UI: URL de la API, token de la sesión y diálogos nativos de archivos.
import { contextBridge, ipcRenderer, webUtils } from 'electron'

const config = ipcRenderer.sendSync('vedit:config') as { apiBase: string; token: string } | null
if (config) {
  contextBridge.exposeInMainWorld('vedit', {
    apiBase: config.apiBase,
    token: config.token,
    pickMedia: (): Promise<string[]> => ipcRenderer.invoke('vedit:pick-media'),
    pickProject: (): Promise<string | null> => ipcRenderer.invoke('vedit:pick-project'),
    pickFolder: (): Promise<string | null> => ipcRenderer.invoke('vedit:pick-folder'),
    // Ruta real de un archivo arrastrado a la ventana.
    pathForFile: (file: File): string => webUtils.getPathForFile(file),
    revealPath: (path: string): Promise<void> => ipcRenderer.invoke('vedit:reveal', path),
  })
}
