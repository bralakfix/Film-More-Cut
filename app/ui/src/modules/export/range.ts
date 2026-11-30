// Qué parte del montaje se exporta (todo, un tramo de entrada a salida o el tramo de los clips seleccionados), en códigos
// de tiempo HH:MM:SS:FF como los del visor, y el tamaño estimado. Lógica pura: se prueba sin la ventana.
import { framesToFlicks, type Rate } from '../../shared/timebase'

export type RangeMode = 'all' | 'range' | 'selection'

export interface Span {
  start: number // flicks
  end: number
}

interface ClipLike {
  id: string
  timeline_start: number
  duration: number
}

/** Tramo que ocupan los clips seleccionados (del primer inicio al último final), o null sin selección. */
export function selectionSpan(tracks: { clips: ClipLike[] }[], selection: ReadonlySet<string>): Span | null {
  const chosen = tracks.flatMap((t) => t.clips.filter((c) => selection.has(c.id)))
  if (!chosen.length) return null
  return {
    start: Math.min(...chosen.map((c) => c.timeline_start)),
    end: Math.max(...chosen.map((c) => c.timeline_start + c.duration)),
  }
}

/** HH:MM:SS:FF (o MM:SS:FF) a flicks; null si no es un código válido para esa frecuencia. */
export function parseTimecode(text: string, rate: Rate): number | null {
  const parts = text.trim().split(':')
  if (parts.length < 3 || parts.length > 4 || parts.some((p) => !/^\d{1,3}$/.test(p))) return null
  const [h, m, s, f] = (parts.length === 3 ? ['0', ...parts] : parts).map(Number)
  const nominal = Math.round(rate.num / rate.den)
  if (m >= 60 || s >= 60 || f >= nominal) return null
  return framesToFlicks(((h * 60 + m) * 60 + s) * nominal + f, rate)
}

/** Por qué no vale un tramo (o null): la salida tras la entrada y ambos dentro del montaje. */
export function spanProblem(span: Span | null, total: number): string | null {
  if (!span) return 'Escribe la entrada y la salida como HH:MM:SS:FF.'
  if (span.start < 0 || span.start >= total) return 'La entrada está fuera del montaje.'
  if (span.end <= span.start) return 'La salida debe ir después de la entrada.'
  if (span.end > total) return 'La salida está después del final del montaje.'
  return null
}

export interface SizeEstimate {
  method: 'bitrate' | 'samples' | null
  bytes?: number
  low?: number
  high?: number
  duration_s: number
  samples?: number
}

function size(bytes: number): string {
  if (bytes >= 2 ** 30) return `${(bytes / 2 ** 30).toFixed(2).replace('.', ',')} GB`
  if (bytes >= 2 ** 20) return `${(bytes / 2 ** 20).toFixed(1).replace('.', ',')} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/** Texto del tamaño estimado: solo el valor si el margen es menor del 1 % (WAV); si no, el valor y su margen. */
export function estimateText(e: SizeEstimate): string {
  if (e.bytes == null || e.low == null || e.high == null) return ''
  if (e.high - e.low < e.bytes * 0.01) return size(e.bytes)
  return `≈ ${size(e.bytes)} (entre ${size(e.low)} y ${size(e.high)})`
}
