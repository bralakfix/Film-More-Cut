// Página de exportación offscreen: la ventana oculta de Electron la carga, dibuja los fotogramas de la escena con el mismo
// `drawScene` que la vista previa y los devuelve como PNG con transparencia. Se compila aparte (vite.scene.config.ts).
import { drawScene, type DrawableImage } from './draw'
import type { Scene } from './types'

interface Job {
  scene: Scene
  width: number
  height: number
  times: number[]
  assets: Record<string, string>
  fonts: string
  /** Comprueba además que un <canvas> del documento (lo que usa la vista previa) da los mismos píxeles que el lienzo offscreen. */
  verify?: boolean
}

interface Bridge {
  getJob: () => Promise<Job>
  readFile: (path: string) => Promise<ArrayBuffer>
  saveFrame: (index: number, png: ArrayBuffer) => Promise<void>
  done: (error?: string, report?: unknown) => void
}

const bridge = (window as unknown as { sceneJob: Bridge }).sceneJob

async function loadFonts(job: Job): Promise<void> {
  const index = JSON.parse(new TextDecoder().decode(await bridge.readFile(`${job.fonts}/fonts.json`)).replace(/^﻿/, '')) as {
    file: string
    family: string
    style: string
  }[]
  for (const row of index) {
    const data = await bridge.readFile(`${job.fonts}/${row.file}`)
    const face = new FontFace(row.family, data, {
      weight: row.style === 'Bold' ? '700' : '400',
      style: row.style === 'Italic' ? 'italic' : 'normal',
    })
    document.fonts.add(await face.load())
  }
}

async function main(): Promise<void> {
  const job = await bridge.getJob()
  await loadFonts(job)
  const images = new Map<string, DrawableImage>()
  for (const [src, path] of Object.entries(job.assets)) {
    const data = await bridge.readFile(path)
    images.set(src, await createImageBitmap(new Blob([data])))
  }
  const canvas = new OffscreenCanvas(job.width, job.height)
  const ctx = canvas.getContext('2d', { alpha: true })!
  const dom = job.verify ? document.createElement('canvas') : null
  if (dom) {
    dom.width = job.width
    dom.height = job.height
  }
  const report = { frames: job.times.length, compared: 0, mismatched_pixels: 0, max_channel_diff: 0 }
  for (let i = 0; i < job.times.length; i++) {
    drawScene(ctx, job.scene, job.times[i], job.width, job.height, { images })
    if (dom) {
      const dctx = dom.getContext('2d', { alpha: true })!
      drawScene(dctx, job.scene, job.times[i], job.width, job.height, { images })
      const a = ctx.getImageData(0, 0, job.width, job.height).data
      const b = dctx.getImageData(0, 0, job.width, job.height).data
      report.compared++
      for (let k = 0; k < a.length; k += 4) {
        const d = Math.max(Math.abs(a[k] - b[k]), Math.abs(a[k + 1] - b[k + 1]), Math.abs(a[k + 2] - b[k + 2]), Math.abs(a[k + 3] - b[k + 3]))
        if (d > 0) report.mismatched_pixels++
        if (d > report.max_channel_diff) report.max_channel_diff = d
      }
    }
    const blob = await canvas.convertToBlob({ type: 'image/png' })
    await bridge.saveFrame(i, await blob.arrayBuffer())
  }
  bridge.done(undefined, report)
}

main().catch((e) => bridge.done(e instanceof Error ? `${e.message}\n${e.stack ?? ''}` : String(e)))
