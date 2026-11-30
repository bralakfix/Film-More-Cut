// Recursos de una escena para la vista previa: fuentes (las mismas del motor, vía la API) e imágenes. La exportación
// los carga por su cuenta en Electron (entry.ts); el dibujo (draw.ts) es el mismo.
import { bridge, fontUrl, mediaUrl } from '../../api/client'
import { sceneFonts, sceneImages } from './helpers'
import type { DrawableImage, Resources } from './draw'
import type { Scene } from './types'

const fontPromises = new Map<string, Promise<void>>()

/** Carga una fuente instalada (una sola vez) para poder dibujar texto con ella. */
function loadFont(family: string, style: string): Promise<void> {
  const key = `${family}|${style}`
  let p = fontPromises.get(key)
  if (!p) {
    const face = new FontFace(family, `url("${fontUrl(family, style)}")`, {
      weight: style === 'Bold' ? '700' : '400',
      style: style === 'Italic' ? 'italic' : 'normal',
    })
    p = face
      .load()
      .then((f) => {
        document.fonts.add(f)
      })
      .catch(() => undefined)
    fontPromises.set(key, p)
  }
  return p
}

const imagePromises = new Map<string, Promise<DrawableImage | null>>()

function imageUrl(src: string): string {
  const b = bridge()
  const [kind, rest] = [src.slice(0, src.indexOf(':')), src.slice(src.indexOf(':') + 1)]
  if (kind === 'media') return mediaUrl(rest, 'stream')
  const q = b.token ? `?token=${encodeURIComponent(b.token)}` : ''
  return `${b.apiBase}/api/assets/${rest.split('/').map(encodeURIComponent).join('/')}${q}`
}

function loadImage(src: string): Promise<DrawableImage | null> {
  let p = imagePromises.get(src)
  if (!p) {
    p = new Promise<DrawableImage | null>((resolve) => {
      const img = new Image()
      img.onload = () => resolve(Object.assign(img, { width: img.naturalWidth, height: img.naturalHeight }) as DrawableImage)
      img.onerror = () => resolve(null)
      img.src = imageUrl(src)
    })
    imagePromises.set(src, p)
  }
  return p
}

/** Prepara fuentes e imágenes de una escena. `images` se va llenando; devuelve cuando todo está cargado. */
export async function prepareScene(scene: Scene, res: Resources): Promise<void> {
  const jobs: Promise<unknown>[] = sceneFonts(scene).map(([family, style]) => loadFont(family, style))
  for (const src of sceneImages(scene)) {
    jobs.push(
      loadImage(src).then((img) => {
        if (img) res.images.set(src, img)
      }),
    )
  }
  await Promise.all(jobs)
}
