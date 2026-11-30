// Cálculos de la franja de comentarios (entre la regla y las pistas): dónde va cada burbuja, cuánto texto cabe y adónde
// cae un comentario arrastrado. Sin React, para probarlos sueltos.
import type { CommentItem } from '../../api/types'
import type { Rate } from '../../shared/timebase'
import { flicksToPx, pxToFlicks, snapFrame, snapTime } from './math'

/** Altura de la franja abierta y plegada (px). */
export const COMMENT_LANE_H = 30
export const COMMENT_LANE_FOLDED_H = 16
/** Ancho máximo del texto junto a una burbuja y separación mínima con la siguiente (px). */
export const LABEL_MAX_PX = 180
const LABEL_GAP_PX = 6
const BUBBLE_PX = 14

export interface BubbleLayout {
  comment: CommentItem
  x: number
  /** Ancho disponible para el texto (0: no cabe y solo se ve la burbuja). */
  labelPx: number
  /** Ancho del tramo que señala (0 si es un punto). */
  rangePx: number
}

/** Coloca las burbujas por su instante; el texto de cada una llega como mucho hasta la siguiente. */
export function layoutBubbles(comments: CommentItem[], zoom: number): BubbleLayout[] {
  const sorted = [...comments].sort((a, b) => a.time - b.time)
  return sorted.map((comment, i) => {
    const x = flicksToPx(comment.time, zoom)
    const next = sorted[i + 1]
    const room = next ? flicksToPx(next.time, zoom) - x - BUBBLE_PX - LABEL_GAP_PX : LABEL_MAX_PX
    const labelPx = Math.max(0, Math.min(LABEL_MAX_PX, room))
    const rangePx = comment.duration ? flicksToPx(comment.duration, zoom) : 0
    return { comment, x, labelPx: labelPx < 24 ? 0 : labelPx, rangePx }
  })
}

/** Burbujas que se pisarían a la escala actual, juntas en una (etapa 7 original del plan A–H, C3). */
export interface BubbleGroup {
  x: number
  /** De izquierda a derecha; con una sola, se dibuja como siempre. */
  items: BubbleLayout[]
  /** Ancho para el texto («N comentarios» o el del comentario), hasta el grupo siguiente. */
  labelPx: number
}

/** Junta en un grupo las burbujas que empiezan a menos de un ancho de burbuja de la primera del grupo: a esta escala se
 *  dibujarían una encima de otra y solo se podría pulsar la de arriba. Solo cambia el dibujo: los comentarios no se
 *  tocan. `keepApart` (el que se está arrastrando) nunca se agrupa, para que siga viéndose mientras se mueve. */
export function groupBubbles(layout: BubbleLayout[], keepApart: string | null = null): BubbleGroup[] {
  const groups: BubbleGroup[] = []
  for (const b of layout) {
    const last = groups[groups.length - 1]
    const joinable = last && b.comment.id !== keepApart && last.items[0].comment.id !== keepApart && b.x - last.x < BUBBLE_PX
    if (joinable) last.items.push(b)
    else groups.push({ x: b.x, items: [b], labelPx: 0 })
  }
  groups.forEach((g, i) => {
    if (g.items.length === 1) return void (g.labelPx = g.items[0].labelPx)
    const next = groups[i + 1]
    const room = next ? next.x - g.x - BUBBLE_PX - LABEL_GAP_PX : LABEL_MAX_PX
    const px = Math.max(0, Math.min(LABEL_MAX_PX, room))
    g.labelPx = px < 24 ? 0 : px
  })
  return groups
}

/** Instante al que va un comentario arrastrado `dxPx` píxeles: ajustado a fotograma, al imán si está activo y nunca
 *  antes del inicio. */
export function draggedTime(start: number, dxPx: number, zoom: number, rate: Rate, targets: number[], threshold: number): number {
  const raw = Math.max(0, start + pxToFlicks(dxPx, zoom))
  return snapFrame(snapTime(raw, targets, threshold), rate)
}

/** Posición horizontal del editor flotante (ancho `width`) para que no se salga de la franja visible. */
export function popoverLeft(x: number, width: number, viewStart: number, viewWidth: number): number {
  return Math.max(viewStart + 4, Math.min(x - 12, viewStart + viewWidth - width - 4))
}
