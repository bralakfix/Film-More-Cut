// Cálculo puro de la línea de tiempo (sin DOM): conversión píxel↔tiempo, imanes, límites de recorte y regla.
// Replica las reglas del backend (vedit_engine.timeline) para dar respuesta inmediata al arrastrar;
// el backend sigue siendo quien valida y rechaza cualquier operación inválida.
import type { Clip, Track } from '../../api/types'
import { FLICKS_PER_SECOND as F, type Rate, framesToFlicks } from '../../shared/timebase'

export const clipEnd = (c: Clip): number => c.timeline_start + c.duration

export function frameLength(rate: Rate): number {
  return framesToFlicks(1, rate)
}

export function snapFrame(t: number, rate: Rate): number {
  const frame = frameLength(rate)
  return framesToFlicks(Math.round(t / frame), rate)
}

export function floorFrame(t: number, rate: Rate): number {
  const frame = frameLength(rate)
  return framesToFlicks(Math.floor(t / frame), rate)
}

export function ceilFrame(t: number, rate: Rate): number {
  const frame = frameLength(rate)
  return framesToFlicks(Math.ceil(t / frame), rate)
}

export const flicksToPx = (t: number, pxPerSecond: number): number => (t / F) * pxPerSecond
export const pxToFlicks = (px: number, pxPerSecond: number): number => Math.round((px / pxPerSecond) * F)

/** Ids que van con `ids` al mover, copiar o eliminar: los vinculados (`link`) y los del mismo grupo (`group`), en
 *  cadena (el audio vinculado a un clip agrupado también va). Como `_with_companions` del motor. */
export function companionIds(clips: Clip[], ids: Iterable<string>): string[] {
  const byLink = new Map<string, Clip[]>()
  const byGroup = new Map<string, Clip[]>()
  for (const c of clips) {
    if (c.link) byLink.set(c.link, [...(byLink.get(c.link) ?? []), c])
    if (c.group) byGroup.set(c.group, [...(byGroup.get(c.group) ?? []), c])
  }
  const found = [...new Set(ids)]
  const seen = new Set(found)
  const pending = [...found]
  const byId = new Map(clips.map((c) => [c.id, c]))
  while (pending.length) {
    const clip = byId.get(pending.pop()!)
    if (!clip) continue
    for (const other of [...(clip.link ? byLink.get(clip.link)! : []), ...(clip.group ? byGroup.get(clip.group)! : [])]) {
      if (!seen.has(other.id)) {
        seen.add(other.id)
        found.push(other.id)
        pending.push(other.id)
      }
    }
  }
  return found
}

/** Los clips del grupo de `clip` (él incluido), o solo él si no está agrupado. */
export function groupIds(clips: Clip[], clip: Clip): string[] {
  return clip.group ? clips.filter((c) => c.group === clip.group).map((c) => c.id) : [clip.id]
}

export function timelineEnd(tracks: Track[]): number {
  return tracks.reduce((end, t) => t.clips.reduce((e, c) => Math.max(e, clipEnd(c)), end), 0)
}

/** ¿Se puede colocar un clip [start, start+duration) en la pista ignorando ciertos clips? */
export function canPlace(track: Track, start: number, duration: number, ignore: ReadonlySet<string> = new Set()): boolean {
  if (start < 0) return false
  return track.clips.every((c) => ignore.has(c.id) || clipEnd(c) <= start || c.timeline_start >= start + duration)
}

export function neighbours(track: Track, clip: Clip): { prevEnd: number; nextStart: number } {
  let prevEnd = 0
  let nextStart = Infinity
  for (const c of track.clips) {
    if (c.id === clip.id) continue
    if (clipEnd(c) <= clip.timeline_start) prevEnd = Math.max(prevEnd, clipEnd(c))
    else if (c.timeline_start >= clipEnd(clip)) nextStart = Math.min(nextStart, c.timeline_start)
  }
  return { prevEnd, nextStart }
}

/** Puntos a los que se pega el arrastre: 0, el cabezal y los bordes de los clips no arrastrados. */
export function snapTargets(tracks: Track[], exclude: ReadonlySet<string>, playhead: number, markers: readonly { time: number }[] = []): number[] {
  const targets = [0, playhead]
  for (const t of tracks) for (const c of t.clips) if (!exclude.has(c.id)) targets.push(c.timeline_start, clipEnd(c))
  for (const m of markers) targets.push(m.time) // también los marcadores (p. ej. los del ritmo de la música)
  return targets
}

/** Ajusta `t` al objetivo más cercano si está a menos de `threshold`; si no, lo deja igual. */
export function snapTime(t: number, targets: number[], threshold: number): number {
  let best = t
  let bestDistance = threshold + 1
  for (const target of targets) {
    const d = Math.abs(target - t)
    if (d <= threshold && d < bestDistance) {
      best = target
      bestDistance = d
    }
  }
  return best
}

/** Desplazamiento (en flicks) de un bloque de clips con imán opcional sobre sus bordes y alineado a fotogramas. */
export function snapMove(clips: Clip[], dt: number, targets: number[], threshold: number, rate: Rate): number {
  let best = dt
  let bestDistance = Infinity
  if (threshold > 0) {
    for (const c of clips) {
      for (const edge of [c.timeline_start + dt, clipEnd(c) + dt]) {
        for (const target of targets) {
          const d = Math.abs(target - edge)
          if (d <= threshold && d < bestDistance) {
            best = dt + (target - edge)
            bestDistance = d
          }
        }
      }
    }
  }
  const frame = frameLength(rate)
  best = Math.round(best / frame) * frame
  // Un bloque no puede empezar antes de 0.
  const earliest = Math.min(...clips.map((c) => c.timeline_start))
  return Math.max(best, -earliest)
}

export interface TrimLimits {
  rate: Rate
  /** Duración del medio en flicks; null para imágenes (sin límite de material). */
  mediaDuration: number | null
  prevEnd: number
  nextStart: number
}

/** Nuevo borde del clip, limitado como lo haría el backend. Devuelve el tiempo del borde en la línea de tiempo. */
export function clampTrim(clip: Clip, edge: 'start' | 'end', desired: number, lim: TrimLimits): number {
  const frame = frameLength(lim.rate)
  const sourceIn = clip.source_in ?? 0
  if (edge === 'start') {
    const lowest = Math.max(lim.prevEnd, lim.mediaDuration === null ? 0 : clip.timeline_start - sourceIn)
    const highest = clipEnd(clip) - frame
    return Math.min(Math.max(snapFrame(desired, lim.rate), ceilFrame(lowest, lim.rate)), highest)
  }
  const lowest = clip.timeline_start + frame
  const material = lim.mediaDuration === null ? Infinity : clip.timeline_start + (lim.mediaDuration - sourceIn)
  const limit = Math.min(lim.nextStart, material)
  const highest = Number.isFinite(limit) ? floorFrame(limit, lim.rate) : Infinity
  return Math.max(Math.min(snapFrame(desired, lim.rate), highest), lowest)
}

export interface Tick {
  t: number
  label: string
  major: boolean
}

const STEPS_SECONDS = [1 / 30, 0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600]

export function formatRuler(seconds: number, step: number): string {
  const total = Math.max(0, seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor(total / 60) % 60
  const s = Math.floor(total) % 60
  const base = h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`
  if (step >= 1) return base
  const tenths = Math.round((total - Math.floor(total)) * 10)
  return `${base}.${tenths}`
}

/** Marcas de la regla visibles en [from, to] (flicks) con al menos `minPx` entre marcas principales. */
export function rulerTicks(pxPerSecond: number, from: number, to: number, minPx = 90): Tick[] {
  const step = STEPS_SECONDS.find((s) => s * pxPerSecond >= minPx) ?? STEPS_SECONDS[STEPS_SECONDS.length - 1]
  const minor = step / (step >= 10 ? 5 : step >= 1 ? 4 : 2)
  const ticks: Tick[] = []
  const start = Math.floor(from / F / minor) * minor
  for (let s = Math.max(0, start); s <= to / F + minor; s += minor) {
    const major = Math.abs(s / step - Math.round(s / step)) < 1e-6
    ticks.push({ t: Math.round(s * F), label: major ? formatRuler(s, step) : '', major })
  }
  return ticks
}

/** Tramo de la regla que se dibuja, en px de la pista (A9-P2): lo visible más un margen, por bloques del ancho de la vista.
 * Así la regla de un montaje de 2 h no monta miles de marcas (86 ms por render medidos con 1000 clips) y solo cambia al
 * desplazarse a otro bloque. `scrollPx` es el desplazamiento horizontal de la línea de tiempo. */
export function rulerWindow(scrollPx: number, viewportPx: number, lanePx: number): [number, number] {
  const chunk = Math.max(400, viewportPx)
  const from = Math.max(0, (Math.floor(scrollPx / chunk) - 1) * chunk)
  return [from, Math.min(lanePx, from + chunk * 4)]
}

/** Clips de una pista que se montan (A9-P2): los que tocan el tramo [fromPx, toPx] de la regla y los de `keep` (los que se
 * están arrastrando o recortando). Con 1000 clips, cambiar el zoom redibujaba todos (~790 ms medidos). */
export function visibleClips<C extends { id: string; timeline_start: number; duration: number }>(
  clips: readonly C[], pxPerSecond: number, fromPx: number, toPx: number, keep: ReadonlySet<string>,
): C[] {
  return clips.filter((c) => {
    if (keep.has(c.id)) return true
    const start = flicksToPx(c.timeline_start, pxPerSecond)
    return start <= toPx && start + flicksToPx(c.duration, pxPerSecond) >= fromPx
  })
}

/** Subtítulos de la franja de la línea de tiempo que se montan: los del tramo [fromPx, toPx]. Con 2 h 44 min eran
 * 2319 botones redibujados en cada cambio del proyecto. */
export function visibleCues<B extends { cue: { start: number; end: number } }>(blocks: readonly B[], pxPerSecond: number, fromPx: number, toPx: number): B[] {
  return blocks.filter(({ cue }) => flicksToPx(cue.start, pxPerSecond) <= toPx && flicksToPx(cue.end, pxPerSecond) >= fromPx)
}

/** Clips que toca un recuadro de selección: los que se solapan con [t0, t1] en las pistas de las filas rowA..rowB
 * (en cualquier orden), con su grupo completo como al hacer clic. Sirven video, audio, gráficos y texto por igual. */
export function clipsInBox(
  tracks: readonly { clips: readonly { id: string; timeline_start: number; duration: number; group?: string | null }[] }[],
  t0: number, t1: number, rowA: number, rowB: number,
): string[] {
  const [from, to] = t0 <= t1 ? [t0, t1] : [t1, t0]
  const [r0, r1] = rowA <= rowB ? [rowA, rowB] : [rowB, rowA]
  const hit = new Set<string>()
  const groups = new Set<string>()
  tracks.forEach((track, i) => {
    if (i < r0 || i > r1) return
    for (const c of track.clips) {
      if (c.timeline_start < to && c.timeline_start + c.duration > from) {
        hit.add(c.id)
        if (c.group) groups.add(c.group)
      }
    }
  })
  if (groups.size) for (const track of tracks) for (const c of track.clips) if (c.group && groups.has(c.group)) hit.add(c.id)
  return [...hit]
}

/** Zoom (px por segundo) que hace caber `duration` flicks en `widthPx`. */
export function fitZoom(duration: number, widthPx: number): number {
  const seconds = Math.max(duration / F, 1)
  return Math.min(400, Math.max(4, (widthPx - 40) / seconds))
}

// ---- Selección múltiple y desplazamiento automático (etapa 6 original del plan A–H, C2) -------------------------

type RangeTrack = { clips: readonly { id: string; timeline_start: number; duration: number; group?: string | null }[] }

/** Mayús+clic: el rango entre el clip `anchorId` (el último elegido) y `targetId`. Son los clips de las pistas entre
 *  ambas (incluidas) que se cruzan con el intervalo de tiempo que va del inicio del primero al final del último; en una
 *  misma pista, los consecutivos entre los dos. Los grupos entran enteros, como en el recuadro. Sin ancla (o si ya no
 *  existe) devuelve null. */
export function rangeSelect(tracks: readonly RangeTrack[], anchorId: string | null, targetId: string): string[] | null {
  if (!anchorId) return null
  const locate = (id: string) => {
    for (let row = 0; row < tracks.length; row++) {
      const clip = tracks[row].clips.find((c) => c.id === id)
      if (clip) return { row, clip }
    }
    return null
  }
  const a = locate(anchorId)
  const b = locate(targetId)
  if (!a || !b) return null
  const t0 = Math.min(a.clip.timeline_start, b.clip.timeline_start)
  const t1 = Math.max(a.clip.timeline_start + a.clip.duration, b.clip.timeline_start + b.clip.duration)
  return clipsInBox(tracks, t0, t1, a.row, b.row)
}

/** Margen junto al borde (px) en el que el arrastre desplaza la vista, y desplazamiento máximo por fotograma. */
export const AUTO_SCROLL_MARGIN = 40
export const AUTO_SCROLL_MAX = 24

/** Cuánto desplazar en este fotograma (px; negativo = hacia el principio) si el puntero está a menos de `margin` del
 *  borde de la zona visible [start, end]: más cuanto más cerca o más allá del borde; 0 en el resto. */
export function autoScrollStep(pointer: number, start: number, end: number, margin = AUTO_SCROLL_MARGIN, max = AUTO_SCROLL_MAX): number {
  if (end - start <= 2 * margin) return 0
  if (pointer < start + margin) return -Math.min(max, Math.ceil((max * (start + margin - pointer)) / margin))
  if (pointer > end - margin) return Math.min(max, Math.ceil((max * (pointer - (end - margin))) / margin))
  return 0
}

/** Geometría de las pistas dentro del contenido desplazable: ancho de las cabeceras, dónde empieza la primera pista y su
 *  alto. */
export interface LaneGeometry {
  headerW: number
  top: number
  rowH: number
}

/** Tiempo (flicks) y fila de un punto en coordenadas del CONTENIDO (no de la pantalla): no cambian si la vista se
 *  desplaza, así que el recuadro queda anclado aunque haya desplazamiento automático o con la rueda. */
export function contentPoint(x: number, y: number, zoom: number, g: LaneGeometry, rows: number): { time: number; row: number } {
  return {
    time: Math.max(0, pxToFlicks(x - g.headerW, zoom)),
    row: Math.max(0, Math.min(rows - 1, Math.floor((y - g.top) / g.rowH))),
  }
}

/** Clips tocados por un recuadro entre dos puntos del contenido. */
export function boxHit(
  tracks: readonly RangeTrack[], a: { x: number; y: number }, b: { x: number; y: number }, zoom: number, g: LaneGeometry,
): string[] {
  const p = contentPoint(a.x, a.y, zoom, g, tracks.length)
  const q = contentPoint(b.x, b.y, zoom, g, tracks.length)
  return clipsInBox(tracks, p.time, q.time, p.row, q.row)
}
