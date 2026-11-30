import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

// Paquete de la exportación offscreen de escenas: un solo archivo que carga la ventana oculta de Electron.
export default defineConfig({
  build: {
    lib: {
      entry: fileURLToPath(new URL('./src/render/scene/entry.ts', import.meta.url)),
      formats: ['iife'],
      name: 'veditSceneRender',
      fileName: () => 'scene-render.js',
    },
    outDir: fileURLToPath(new URL('../desktop/dist', import.meta.url)),
    emptyOutDir: false,
    minify: false,
  },
})
