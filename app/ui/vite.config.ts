import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const testsDir = fileURLToPath(new URL('../../tests/ui', import.meta.url))

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    host: '127.0.0.1',
    // En modo navegador (sin Electron) la API se sirve por proxy desde el backend de desarrollo.
    proxy: { '/api': { target: 'http://127.0.0.1:8765', ws: true } },
  },
  build: { outDir: 'dist', emptyOutDir: true },
  test: {
    dir: testsDir,
    include: ['**/*.test.ts'],
  },
})
