// Dónde queda el bloque de un subtítulo en el lienzo, con la misma geometría que el ASS de vedit_engine.captions
// (tamaño en % del lado corto, márgenes, ancho medio de carácter y líneas). libass lo dibuja en otro hilo y no deja
// leer sus píxeles: este rectángulo es el que se usa en el visor para seleccionarlo y arrastrarlo.
import type { CaptionStyle } from '../api/types'

const TEXT_WIDTH_RATIO = 0.56
const UPPER_WIDTH_RATIO = 0.7
const LINE_HEIGHT_RATIO = 1.25
const MIN_CHARS = 12

export interface SubtitleBox {
  /** Rectángulo en píxeles del lienzo del proyecto. */
  x: number
  y: number
  w: number
  h: number
  /** Centro inferior del bloque (el punto que guarda la posición libre). */
  anchorX: number
  anchorY: number
}

export function subtitleBox(style: CaptionStyle, text: string, W: number, H: number): SubtitleBox {
  const size = (Math.min(W, H) * style.size) / 100
  const ratio = style.uppercase ? UPPER_WIDTH_RATIO : TEXT_WIDTH_RATIO
  const usable = W * (1 - (2 * style.margin_h) / 100)
  const maxChars = Math.max(MIN_CHARS, Math.min(style.max_chars, Math.floor(usable / (size * ratio))))
  const chars = Math.max(1, text.length)
  const lines = Math.max(1, Math.ceil(chars / maxChars))
  const w = Math.min(chars, maxChars) * size * ratio + size * 0.4
  const h = lines * size * LINE_HEIGHT_RATIO
  const mv = (H * style.margin_v) / 100
  let anchorX = W / 2
  let bottom: number
  if (style.position === 'custom') {
    anchorX = style.pos_x * W
    bottom = style.pos_y * H
  } else if (style.position === 'top') bottom = mv + h
  else if (style.position === 'middle') bottom = (H + h) / 2
  else bottom = H - mv
  return { x: anchorX - w / 2, y: bottom - h, w, h, anchorX, anchorY: bottom }
}

/** Posición libre tras arrastrar el bloque `dx`, `dy` píxeles del lienzo, dentro del cuadro. */
export function movedPosition(box: SubtitleBox, dx: number, dy: number, W: number, H: number): { pos_x: number; pos_y: number } {
  const clamp = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 1000) / 1000
  return { pos_x: clamp((box.anchorX + dx) / W), pos_y: clamp((box.anchorY + dy) / H) }
}
