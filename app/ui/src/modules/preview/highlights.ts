// Momentos destacados en la interfaz (etapa 3 del plan A–H): tipos de la API de la etapa 2 y funciones PURAS (sin React)
// para validar, ordenar y mostrar. El servicio es quien decide; la validación de aquí solo avisa antes de enviar y sigue
// las mismas reglas que `normalize_ranges` (ai/src/vedit_ai/highlights/find.py).
import type { Job } from '../../api/types'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'

export interface HighlightItem {
  id: string
  start: number // flicks del medio original
  end: number
  center: number
  length_s: number // duración pedida
  score: number
  excitement?: number
  content?: number
  text: string
  reasons: string[]
  adjust?: string[]
  name?: string
  section_id?: string
  range_index?: number
}

export interface HighlightSearch {
  id: string
  media_id: string
  created_at?: string
  seconds: number
  with_transcript: boolean
  notes: string[]
  top?: number
  length_s?: number
  ranges?: [number, number][]
  order?: string[]
  candidates?: number
  highlights: HighlightItem[] // ya en el orden mostrado (manual o cronológico)
}

export interface HighlightSettings {
  default_length_s: number
  min_length_s: number
  max_length_s: number
  max_top: number
  max_ranges: number
}

export const FALLBACK_SETTINGS: HighlightSettings = {
  default_length_s: 30, min_length_s: 5, max_length_s: 300, max_top: 80, max_ranges: 50,
}
export const MIN_RANGE_S = 5
export const MIN_TOTAL_S = 20

export interface Range {
  start: number // flicks
  end: number
}

// ---- Tiempos ---------------------------------------------------------------------------------------------------------
/** «m:ss» o «h:mm:ss» (segundos enteros redondeados). */
export function clock(s: number): string {
  const t = Math.max(0, Math.round(s))
  const h = Math.floor(t / 3600)
  const m = Math.floor((t % 3600) / 60)
  const sec = t % 60
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}` : `${m}:${String(sec).padStart(2, '0')}`
}

/** «1:02:03», «2:05», «45», «1:05,5» o «1:05.5» → segundos; null si no se entiende. */
export function parseClock(text: string): number | null {
  const t = text.trim().replace(',', '.')
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(t)) return null
  const parts = t.split(':').map(Number)
  if (parts.slice(1).some((p) => p >= 60)) return null
  return parts.reduce((acc, p) => acc * 60 + p, 0)
}

export const secondsOf = (flicks: number) => flicks / F
export const flicksOf = (seconds: number) => Math.round(seconds * F)
export const lengthOf = (h: Pick<HighlightItem, 'start' | 'end'>) => (h.end - h.start) / F

/** «12,5 s» con coma decimal; sin decimales si es entero. */
export function secondsText(s: number): string {
  return `${(Math.round(s * 10) / 10).toString().replace('.', ',')} s`
}

// ---- Validación previa (mismas reglas que el servicio) -------------------------------------------------------------
export function topError(n: number, s: HighlightSettings = FALLBACK_SETTINGS): string | null {
  return Number.isInteger(n) && n >= 1 && n <= s.max_top ? null : `Se pueden pedir entre 1 y ${s.max_top} momentos.`
}

export function lengthError(seconds: number, s: HighlightSettings = FALLBACK_SETTINGS): string | null {
  return Number.isFinite(seconds) && seconds >= s.min_length_s && seconds <= s.max_length_s
    ? null
    : 'Cada momento debe durar entre 5 segundos y 5 minutos.'
}

export interface RangeCheck {
  /** Error de cada tramo, por su posición en la lista del usuario. */
  errors: Map<number, string>
  /** Error del conjunto (demasiados, o suman menos de 20 s). */
  global: string | null
  /** Cuántos se unirán por ser contiguos. */
  joined: number
}

/** Tramos (flicks) contra la duración del medio (flicks). Sin tramos = el medio entero (no hay nada que validar aquí). */
export function checkRanges(ranges: Range[], duration: number, s: HighlightSettings = FALLBACK_SETTINGS): RangeCheck {
  const errors = new Map<number, string>()
  const eps = F / 1000 // 1 ms, como el servicio
  if (ranges.length > s.max_ranges) {
    return { errors, global: `Se pueden analizar como mucho ${s.max_ranges} tramos.`, joined: 0 }
  }
  ranges.forEach((r, i) => {
    if (!(r.start >= 0 && r.start < r.end && r.end <= duration + eps)) {
      errors.set(i, 'Debe estar dentro del medio y empezar antes de acabar.')
    } else if (r.end - r.start < MIN_RANGE_S * F - eps) {
      errors.set(i, 'Dura menos de 5 s.')
    }
  })
  const order = ranges.map((r, i) => ({ ...r, i })).sort((a, b) => a.start - b.start || a.end - b.end)
  let joined = 0
  for (let k = 1; k < order.length; k++) {
    const prev = order[k - 1]
    const cur = order[k]
    if (cur.start < prev.end - eps) {
      if (!errors.has(cur.i)) errors.set(cur.i, `Pisa el tramo ${prev.i + 1}.`)
    } else if (cur.start <= prev.end + eps) {
      joined++
    }
  }
  let global: string | null = null
  if (errors.size === 0 && ranges.length > 0) {
    const total = ranges.reduce((acc, r) => acc + (r.end - r.start), 0)
    if (total < MIN_TOTAL_S * F - eps) global = `Los tramos suman ${secondsText(total / F)}: hacen falta al menos 20 s para comparar.`
  }
  return { errors, global, joined }
}

// ---- Orden y selección ----------------------------------------------------------------------------------------------
/** Ids en orden cronológico (inicio, y fin si empatan). */
export function chronologicalIds(items: HighlightItem[]): string[] {
  return [...items].sort((a, b) => a.start - b.start || a.end - b.end).map((h) => h.id)
}

/** El orden que se ve ¿es el manual? (el servicio guarda `order` solo si el usuario reordenó). */
export const isManualOrder = (s: HighlightSearch) => (s.order?.length ?? 0) > 0

/** Mueve `id` una posición (−1 arriba, +1 abajo). Fuera de los extremos no cambia nada. */
export function moveId(ids: string[], id: string, dir: -1 | 1): string[] {
  const i = ids.indexOf(id)
  const j = i + dir
  if (i < 0 || j < 0 || j >= ids.length) return ids
  const out = [...ids]
  ;[out[i], out[j]] = [out[j], out[i]]
  return out
}

/** Selección que sigue existiendo tras editar, quitar o reordenar (los ids son estables). */
export function keepSelection(selected: ReadonlySet<string>, items: HighlightItem[]): Set<string> {
  const ids = new Set(items.map((h) => h.id))
  return new Set([...selected].filter((id) => ids.has(id)))
}

/** Ids marcados en el ORDEN MOSTRADO (es el orden en que se guardan y se envían). */
export function selectedInOrder(items: HighlightItem[], selected: ReadonlySet<string>): string[] {
  return items.filter((h) => selected.has(h.id)).map((h) => h.id)
}

/** ¿Ya está guardado? Solo si su sección sigue existiendo (si se deshizo, se puede guardar otra vez). */
export function isSaved(h: HighlightItem, sectionIds: ReadonlySet<string>): boolean {
  return !!h.section_id && sectionIds.has(h.section_id)
}

export const displayName = (h: HighlightItem, position: number) => h.name || `Momento ${position + 1}`

// ---- Tareas y búsquedas -------------------------------------------------------------------------------------------
const ACTIVE = ['queued', 'running', 'cancelling']

/** La tarea de búsqueda de ESTE medio más reciente (la lista de tareas viene de la más nueva a la más antigua). */
export function jobForMedia(jobs: Job[], mediaId: string): Job | undefined {
  return jobs.find((j) => j.type === 'highlights.find' && (j.params as { media_id?: string }).media_id === mediaId)
}

export const isRunning = (job: Job | undefined) => !!job && ACTIVE.includes(job.status)

/** Búsqueda que se muestra: la elegida si sigue existiendo; si no, la más reciente. */
export function pickSearch(searches: HighlightSearch[], wanted: string | null): HighlightSearch | null {
  return searches.find((s) => s.id === wanted) ?? searches[0] ?? null
}

/** Texto corto de una búsqueda para el selector de búsquedas anteriores. */
export function searchLabel(s: HighlightSearch): string {
  const when = s.created_at ? new Date(s.created_at).toLocaleString('es-ES', { dateStyle: 'short', timeStyle: 'short' }) : ''
  const parts = [`${s.highlights.length} momentos`]
  if (s.length_s) parts.push(`de ${secondsText(s.length_s)}`)
  if (s.ranges && s.ranges.length > 1) parts.push(`${s.ranges.length} tramos`)
  return [when, parts.join(' ')].filter(Boolean).join(' · ')
}

/** « · en 1:00–6:00» o « · en 3 tramos»; vacío si se analizó el medio entero (o la búsqueda es anterior a los tramos). */
export function rangesText(s: HighlightSearch, duration: number): string {
  const r = s.ranges ?? []
  if (r.length === 0 || (r.length === 1 && r[0][0] <= 0 && r[0][1] >= duration - F / 1000)) return ''
  if (r.length === 1) return ` · en ${clock(r[0][0] / F)}–${clock(r[0][1] / F)}`
  return ` · en ${r.length} tramos`
}

// ---- Errores --------------------------------------------------------------------------------------------------------
/** Errores que se enseñan JUNTO al elemento que los causó (no en la barra global del proyecto). */
const LOCAL_CODES = new Set([
  'highlights.overlap', 'highlights.bad_length', 'highlights.bad_range', 'highlights.bad_argument',
  'highlights.already_saved', 'highlights.nothing', 'highlights.unknown_item', 'highlights.bad_order',
  'highlights.ranges_overlap', 'highlights.range_too_short', 'highlights.too_many_ranges', 'highlights.too_short',
  'highlights.bad_top', 'highlights.no_audio', 'highlights.derived', 'media.offline', 'sections.too_many',
])

export interface UiError {
  code: string
  message: string
  local: boolean
}

export function toUiError(e: unknown): UiError {
  const code = typeof e === 'object' && e !== null && 'code' in e ? String((e as { code: unknown }).code) : 'error'
  const message = e instanceof Error ? e.message : String(e)
  return { code, message, local: LOCAL_CODES.has(code) }
}

/** ¿Hay que recargar la lista? (la búsqueda o el momento ya no existen) */
export const needsReload = (code: string) => code === 'highlights.unknown' || code === 'highlights.unknown_item'

// ---- Forma de onda --------------------------------------------------------------------------------------------------
export interface WaveMark {
  start: number // segundos
  end: number
  /** `note`: notas sobre el original (etapa 4), una línea fina; las demás son de los destacados (etapa 3). */
  kind: 'range' | 'moment' | 'selected' | 'note'
}

/** Marcas para la forma de onda: tramos de análisis (los de la búsqueda, o los que se están configurando) y momentos
 *  (los marcados, resaltados). Sin búsqueda ni tramos: ninguna. */
export function waveMarks(
  search: HighlightSearch | null, selected: ReadonlySet<string>, draftRanges: Range[] = [], duration = 0,
): WaveMark[] {
  const marks: WaveMark[] = []
  const ranges = draftRanges.length ? draftRanges.map((r) => [r.start, r.end] as [number, number]) : search?.ranges ?? []
  // El medio entero no se pinta como tramo (no aporta nada).
  const whole = ranges.length === 1 && ranges[0][0] <= 0 && ranges[0][1] >= duration - F / 1000
  if (!whole) for (const [a, b] of ranges) marks.push({ start: a / F, end: b / F, kind: 'range' })
  for (const h of search?.highlights ?? []) {
    marks.push({ start: h.start / F, end: h.end / F, kind: selected.has(h.id) ? 'selected' : 'moment' })
  }
  return marks
}
