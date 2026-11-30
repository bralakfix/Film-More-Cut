// Lógica pura del reproductor de montaje: qué clips están activos, qué instante del medio toca
// y cuánto suena/se ve cada uno (volumen, silencio, solo, fundidos). Misma semántica que la exportación.
import type { Clip, Track } from '../api/types'
import { FLICKS_PER_SECOND as F } from '../shared/timebase'
import { automated, type Automation } from './automation'

/** Capa en el visor de una pista: la fila 0 (arriba en la línea de tiempo) se dibuja encima, como en la exportación. */
export const layerZ = (row: number): string => String(1000 - row)

/** Pone la capa de la fila `row` a los elementos de un clip (el video o el gráfico y sus lienzos de color y efectos) si
 *  no la tienen ya. Hace falta al reordenar pistas: los elementos ya creados conservaban la capa de su fila antigua
 *  (etapa 7 original del plan A–H). Devuelve si cambió algo. */
export function restack(els: readonly ({ style: { zIndex: string } } | null | undefined)[], row: number): boolean {
  const z = layerZ(row)
  let changed = false
  for (const el of els) {
    if (el && el.style.zIndex !== z) {
      el.style.zIndex = z
      changed = true
    }
  }
  return changed
}

export interface Located {
  track: Track
  clip: Clip
  /** Posición de la pista: 0 = fila superior. */
  row: number
}

const clipEnd = (c: Clip) => c.timeline_start + c.duration

export function clipsAt(tracks: Track[], t: number): Located[] {
  const out: Located[] = []
  tracks.forEach((track, row) => {
    for (const clip of track.clips) if (clip.timeline_start <= t && t < clipEnd(clip)) out.push({ track, clip, row })
  })
  return out
}

/** Clips activos en [t, t + lookahead): los que se están reproduciendo y los que entran enseguida. */
export function clipsNear(tracks: Track[], t: number, lookahead: number): Located[] {
  const out: Located[] = []
  tracks.forEach((track, row) => {
    for (const clip of track.clips) if (clip.timeline_start < t + lookahead && clipEnd(clip) > t) out.push({ track, clip, row })
  })
  return out
}

/** Velocidad del clip (1 = normal, 0 = fotograma congelado). */
export function clipSpeed(clip: Clip): number {
  const s = clip.speed
  return s && s.den ? s.num / s.den : 1
}

/** Segundo del medio que corresponde al instante `t` de la línea de tiempo (con la velocidad del clip). */
export function mediaSeconds(clip: Clip, t: number): number {
  return ((clip.source_in ?? 0) + (t - clip.timeline_start) * clipSpeed(clip)) / F
}

const automation = (clip: Clip): Automation | undefined => clip.automation as Automation | undefined

const param = (clip: Clip, key: string, fallback: number): number => {
  const v = clip.params?.[key]
  return typeof v === 'number' ? v : fallback
}

/** Factor 0..1 de los fundidos de entrada y salida (rampa lineal, como afade/fade de FFmpeg). */
export function fadeFactor(clip: Clip, t: number): number {
  const into = t - clip.timeline_start
  const left = clipEnd(clip) - t
  const fadeIn = Math.min(param(clip, 'fade_in', 0), clip.duration)
  const fadeOut = Math.min(param(clip, 'fade_out', 0), clip.duration)
  let f = 1
  if (fadeIn > 0 && into < fadeIn) f = Math.min(f, Math.max(0, into / fadeIn))
  if (fadeOut > 0 && left < fadeOut) f = Math.min(f, Math.max(0, left / fadeOut))
  return f
}

/** Si `t` cae dentro de un tramo a saltar (ordenados), el instante donde termina; si no, null. Sirve para
 *  previsualizar un montaje sin los cortes propuestos antes de aplicarlos. */
export function skipTarget(ranges: [number, number][], t: number): number | null {
  for (const [s, e] of ranges) {
    if (t >= s && t < e) return e
    if (s > t) break
  }
  return null
}

export const dbToGain = (db: number): number => 10 ** (db / 20)

export function anySolo(tracks: Track[]): boolean {
  return tracks.some((t) => t.solo)
}

/** Ganancia lineal del audio de un clip (0 si la pista o el clip están en silencio, o si otra pista está en solo).
 *  `span` suma los fundidos de entrada y salida que cubren una transición con el clip vecino. */
export function audioGain(track: Track, clip: Clip, t: number, soloActive: boolean, span?: ClipTransitionSpan): number {
  if (track.muted || (soloActive && !track.solo) || clip.params?.mute_audio === true) return 0
  if (t < clip.timeline_start || t >= clipEnd(clip)) return 0
  const keyed = automated(automation(clip), 'volume_db', t - clip.timeline_start, 0) // dB que se suman al volumen fijo
  let f = fadeFactor(clip, t)
  if (span && span.lead > 0) f = Math.min(f, Math.max(0, (t - clip.timeline_start) / span.lead))
  if (span && span.tail > 0) f = Math.min(f, Math.max(0, (clipEnd(clip) - t) / span.tail))
  return dbToGain(param(clip, 'volume_db', 0) + (track.volume_db ?? 0) + keyed) * f
}

export interface VisualStyle {
  opacity: number
  transform: string
  /** Origen de la transformación: solo cuando hay zoom (entonces la fórmula usa el origen en la esquina). */
  origin?: string
  /** Recorte (`clip-path: inset(...)`), en coordenadas del elemento antes de transformarlo: no mueve la imagen. */
  clipPath?: string
}

/** Paso de una transformación CSS. Las traslaciones son porcentajes del elemento (el lienzo entero). */
export type TransformOp =
  | { kind: 'translate'; x: number; y: number }
  | { kind: 'rotate'; deg: number }
  | { kind: 'scale'; x: number; y: number }

const n = (v: number): string => String(Math.round(v * 1e6) / 1e6)
export function cssOf(ops: TransformOp[]): string {
  return ops
    .map((op) =>
      op.kind === 'translate' ? `translate(${n(op.x)}%, ${n(op.y)}%)` : op.kind === 'rotate' ? `rotate(${n(op.deg)}deg)` : `scale(${n(op.x)}, ${n(op.y)})`,
    )
    .join(' ')
}

/** Tamaño de la imagen ajustada al lienzo («contenida»), como fracción del lienzo. */
export interface Fit {
  w: number
  h: number
}

/** Ventana de un zoom: ampliación `z` y desplazamiento (fracciones del cuadro) para centrar el punto de foco, ajustado
 *  a los bordes. Es la misma fórmula del recorte de la exportación (`crop` tras `scale`). */
export function zoomWindow(z: number, fx: number, fy: number): { x0: number; y0: number } {
  const clampTo = (v: number) => Math.min(Math.max(v, 0), Math.max(0, z - 1))
  return { x0: clampTo(fx * z - 0.5), y0: clampTo(fy * z - 0.5) }
}

/** Pasos de la transformación de un clip (origen en la esquina superior izquierda del elemento, que ocupa el lienzo).
 *  Es la fórmula del motor (timeline/model.py): un punto p de la imagen ajustada, relativo a su centro, va a
 *  P + A + R(rotación)·escala·F(volteo)·(p − A). Con zoom, la imagen ampliada (del tamaño del lienzo) gira y se voltea
 *  alrededor del anclaje como un todo, igual que en la exportación. `fit` = tamaño de la imagen ajustada / lienzo. */
export function transformOps(clip: Clip, t: number, fit: Fit = { w: 1, h: 1 }): TransformOp[] {
  const rel = t - clip.timeline_start
  const auto = automation(clip)
  const scale = param(clip, 'scale', 1)
  const x = automated(auto, 'x', rel, param(clip, 'x', 0))
  const y = automated(auto, 'y', rel, param(clip, 'y', 0))
  const rot = automated(auto, 'rotation', rel, param(clip, 'rotation', 0))
  const flipX = clip.params?.flip_h === true ? -1 : 1
  const flipY = clip.params?.flip_v === true ? -1 : 1
  const ax = param(clip, 'anchor_x', 0.5)
  const ay = param(clip, 'anchor_y', 0.5)
  const zoom = Math.max(1, automated(auto, 'zoom', rel, param(clip, 'zoom', 1)))
  const ops: TransformOp[] = [{ kind: 'translate', x: x * 100, y: y * 100 }]
  if (zoom === 1) {
    const ox = 50 + (ax - 0.5) * fit.w * 100
    const oy = 50 + (ay - 0.5) * fit.h * 100
    ops.push({ kind: 'translate', x: ox, y: oy })
    if (rot) ops.push({ kind: 'rotate', deg: rot })
    ops.push({ kind: 'scale', x: scale * flipX, y: scale * flipY }, { kind: 'translate', x: -ox, y: -oy })
    return ops
  }
  // Escala fija → zoom con recorte (ventana centrada en el foco) → giro/volteo del cuadro alrededor del anclaje.
  const fx = automated(auto, 'focus_x', rel, param(clip, 'focus_x', 0.5))
  const fy = automated(auto, 'focus_y', rel, param(clip, 'focus_y', 0.5))
  const { x0, y0 } = zoomWindow(zoom, fx, fy)
  if (rot || flipX < 0 || flipY < 0) {
    ops.push({ kind: 'translate', x: ax * 100, y: ay * 100 })
    if (rot) ops.push({ kind: 'rotate', deg: rot })
    ops.push({ kind: 'scale', x: flipX, y: flipY }, { kind: 'translate', x: -ax * 100, y: -ay * 100 })
  }
  ops.push(
    { kind: 'translate', x: (zoom * 0.5 * (1 - scale) - x0) * 100, y: (zoom * 0.5 * (1 - scale) - y0) * 100 },
    { kind: 'scale', x: zoom * scale, y: zoom * scale },
  )
  return ops
}

/** Recorte del clip como `inset(arriba derecha abajo izquierda)` en % del elemento (la imagen está centrada y ajustada). */
export function cropInset(clip: Clip, fit: Fit = { w: 1, h: 1 }): string | undefined {
  const l = param(clip, 'crop_left', 0)
  const r = param(clip, 'crop_right', 0)
  const top = param(clip, 'crop_top', 0)
  const b = param(clip, 'crop_bottom', 0)
  if (!l && !r && !top && !b) return undefined
  const mx = ((1 - fit.w) / 2) * 100
  const my = ((1 - fit.h) / 2) * 100
  return `inset(${n(my + top * fit.h * 100)}% ${n(mx + r * fit.w * 100)}% ${n(my + b * fit.h * 100)}% ${n(mx + l * fit.w * 100)}%)`
}

/** Estilo CSS de un clip de vídeo/imagen: opacidad con fundidos, transformación (escala, posición, rotación, volteo,
 *  anclaje y zoom) y recorte. */
/** Modos de fusión: nombre guardado → `mix-blend-mode` de CSS (las mismas fórmulas que el filtro `blend` de la exportación;
 * ver BLEND_MODES en el motor). */
export const BLEND_CSS: Record<string, string> = {
  multiply: 'multiply', screen: 'screen', overlay: 'overlay', darken: 'darken', lighten: 'lighten', difference: 'difference',
  add: 'plus-lighter', hardlight: 'hard-light', dodge: 'color-dodge', burn: 'color-burn',
}

/** `mix-blend-mode` del clip ('' = normal). */
export const blendCss = (clip: Clip): string => BLEND_CSS[String(clip.params?.blend_mode ?? '')] ?? ''

export function visualStyle(clip: Clip, t: number, fit: Fit = { w: 1, h: 1 }): VisualStyle {
  const rel = t - clip.timeline_start
  const auto = automation(clip)
  const opacity = Math.max(0, Math.min(1, automated(auto, 'opacity', rel, param(clip, 'opacity', 1)))) * fadeFactor(clip, t)
  const clipPath = cropInset(clip, fit)
  const turned = automated(auto, 'rotation', rel, param(clip, 'rotation', 0)) !== 0
  const anchored = param(clip, 'anchor_x', 0.5) !== 0.5 || param(clip, 'anchor_y', 0.5) !== 0.5
  if (!turned && !anchored && clip.params?.flip_h !== true && clip.params?.flip_v !== true) {
    // Sin giro, volteo ni anclaje: la forma corta de siempre (misma transformación que `transformOps`).
    const scale = param(clip, 'scale', 1)
    const x = automated(auto, 'x', rel, param(clip, 'x', 0))
    const y = automated(auto, 'y', rel, param(clip, 'y', 0))
    const zoom = Math.max(1, automated(auto, 'zoom', rel, param(clip, 'zoom', 1)))
    if (zoom === 1) return { opacity, transform: `translate(${x * 100}%, ${y * 100}%) scale(${scale})`, clipPath }
    const fx = automated(auto, 'focus_x', rel, param(clip, 'focus_x', 0.5))
    const fy = automated(auto, 'focus_y', rel, param(clip, 'focus_y', 0.5))
    const { x0, y0 } = zoomWindow(zoom, fx, fy)
    const a = zoom * scale
    const tx = (zoom * 0.5 * (1 - scale) - x0 + x) * 100
    const ty = (zoom * 0.5 * (1 - scale) - y0 + y) * 100
    return { opacity, transform: `translate(${tx}%, ${ty}%) scale(${a})`, origin: '0 0', clipPath }
  }
  return { opacity, transform: cssOf(transformOps(clip, t, fit)), origin: '0 0', clipPath }
}

// ---- Transiciones ----------------------------------------------------------------------------------------------------

export interface TransitionInfo {
  prev: Clip
  clip: Clip
  plugin: string
  params: Record<string, unknown>
  duration: number
  /** Flicks que ocupa a cada lado del corte (como en la exportación). */
  before: number
  after: number
  /** Ventana de la transición en la línea de tiempo. */
  start: number
  end: number
  row: number
}

/** Transiciones válidas del montaje (clip que entra pegado al anterior de su pista de video). `frame` = flicks por fotograma. */
export function findTransitions(tracks: Track[], frame: number): TransitionInfo[] {
  const out: TransitionInfo[] = []
  tracks.forEach((track, row) => {
    if (track.kind !== 'video') return
    const clips = [...track.clips].sort((a, b) => a.timeline_start - b.timeline_start)
    for (let i = 1; i < clips.length; i++) {
      const spec = clips[i].transition
      const prev = clips[i - 1]
      if (!spec || clipEnd(prev) !== clips[i].timeline_start) continue
      const frames = Math.max(2, Math.round(spec.duration / frame))
      const half = Math.floor(frames / 2)
      const before = half * frame
      const after = (frames - half) * frame
      out.push({
        prev, clip: clips[i], plugin: spec.plugin, params: (spec.params ?? {}) as Record<string, unknown>,
        duration: frames * frame, before, after, start: clips[i].timeline_start - before, end: clips[i].timeline_start + after, row,
      })
    }
  })
  return out
}

/** Lo que un clip se extiende más allá de sus bordes y lo que cede a una transición: el clip que sale sigue `post` más
 *  allá de su final y el que entra empieza `pre` antes; dentro del clip, la transición cubre `lead` al principio y `tail` al final. */
export interface ClipTransitionSpan {
  pre: number
  post: number
  lead: number
  tail: number
}

export function transitionSpans(trs: TransitionInfo[]): Map<string, ClipTransitionSpan> {
  const spans = new Map<string, ClipTransitionSpan>()
  const get = (id: string) => {
    let s = spans.get(id)
    if (!s) spans.set(id, (s = { pre: 0, post: 0, lead: 0, tail: 0 }))
    return s
  }
  for (const tr of trs) {
    const b = get(tr.clip.id)
    b.pre = tr.before
    b.lead = tr.after
    const a = get(tr.prev.id)
    a.post = tr.after
    a.tail = tr.before
  }
  return spans
}

/** Transición activa en `t` y su progreso (0–1), si la hay. */
export function transitionAt(trs: TransitionInfo[], t: number): { tr: TransitionInfo; progress: number } | null {
  for (const tr of trs) if (t >= tr.start && t < tr.end) return { tr, progress: (t - tr.start) / tr.duration }
  return null
}

const COLOR_DEFAULTS: Record<string, number> = {
  exposure: 0, temperature: 0, tint: 0, shadows: 0, highlights: 0, contrast: 0, saturation: 0,
}

/** ¿El color del clip cambia algo? (mismas reglas que `is_identity` del motor). */
export function isGraded(color: unknown): color is Record<string, unknown> {
  if (!color || typeof color !== 'object') return false
  const c = color as Record<string, unknown>
  if (typeof c.lut === 'string' && c.lut) return true
  if (Object.entries(COLOR_DEFAULTS).some(([k, d]) => typeof c[k] === 'number' && c[k] !== d)) return true
  // Ruedas y HSL (Fase 12): cuentan si algún valor no es cero.
  const anyValue = (group: unknown) =>
    !!group && typeof group === 'object' && Object.values(group).some((t) => Array.isArray(t) && t.some((v) => Number(v) !== 0))
  if (anyValue(c.wheels) || anyValue(c.hsl)) return true
  const curve = c.curve
  return Array.isArray(curve) && curve.some((p) => Array.isArray(p) && Math.abs(Number(p[0]) - Number(p[1])) > 1e-9)
}
