// Funciones puras del editor de subtítulos (sin DOM): tiempos, posición del cursor, agrupación de problemas.
import type { CaptionIssue, CaptionWord, IssueSeverity } from '../../api/types'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'

/** Segundos con dos decimales, p. ej. «12,34». */
export function formatSeconds(flicks: number): string {
  return (flicks / F).toFixed(2).replace('.', ',')
}

/** Acepta «1,5», «1.5», «2» o «0:02,50» (minutos:segundos). Devuelve flicks o null si no es un tiempo válido. */
export function parseSeconds(text: string): number | null {
  const t = text.trim().replace(',', '.')
  if (!t) return null
  const parts = t.split(':')
  if (parts.length > 2 || parts.some((p) => p === '' || !/^\d+(\.\d+)?$/.test(p))) return null
  const seconds = parts.length === 2 ? Number(parts[0]) * 60 + Number(parts[1]) : Number(parts[0])
  return Number.isFinite(seconds) ? Math.round(seconds * F) : null
}

export function wordsText(words: CaptionWord[]): string {
  return words.map((w) => w.text).join(' ')
}

/** Cuántas palabras completas hay antes del cursor: es el índice donde se divide un subtítulo. */
export function wordIndexAtCaret(text: string, caret: number): number {
  const before = text.slice(0, caret)
  // Un cursor en medio de una palabra la deja del lado izquierdo si ya pasó su mitad.
  const tokens = before.trim() === '' ? [] : before.trim().split(/\s+/)
  const inWord = before.length > 0 && !/\s$/.test(before)
  const next = text.slice(caret).match(/^\S*/)?.[0] ?? ''
  if (inWord && tokens.length > 0) {
    const last = tokens[tokens.length - 1]
    return last.length >= (last + next).length / 2 ? tokens.length : tokens.length - 1
  }
  return tokens.length
}

export function canSplitAt(text: string, caret: number): boolean {
  const total = text.trim().split(/\s+/).filter(Boolean).length
  const k = wordIndexAtCaret(text, caret)
  return k >= 1 && k < total
}

const SEVERITY_ORDER: Record<IssueSeverity, number> = { error: 0, warning: 1, info: 2 }

export function worstSeverity(issues: CaptionIssue[]): IssueSeverity | null {
  return issues.reduce<IssueSeverity | null>(
    (worst, i) => (worst === null || SEVERITY_ORDER[i.severity] < SEVERITY_ORDER[worst] ? i.severity : worst),
    null,
  )
}

export function issuesByCue(issues: CaptionIssue[]): Map<string, CaptionIssue[]> {
  const map = new Map<string, CaptionIssue[]>()
  for (const i of issues) {
    if (!i.cue_id) continue
    map.set(i.cue_id, [...(map.get(i.cue_id) ?? []), i])
  }
  return map
}

export const ISSUE_LABEL: Record<string, string> = {
  early: 'Aparece pronto',
  late: 'Aparece tarde',
  lingers: 'Se queda demasiado',
  too_short: 'Muy corto',
  fast_reading: 'Lectura rápida',
  too_long: 'Texto largo',
  overlap: 'Solape',
  cut_words: 'Palabras cortadas',
  uncertain: 'Palabras dudosas',
  small_text: 'Texto pequeño',
  low_contrast: 'Poco contraste',
  outside_safe_area: 'Fuera del área segura',
  platform_ui: 'Interfaz de la red social',
}

export function formatBytes(n: number): string {
  if (n >= 2 ** 30) return `${(n / 2 ** 30).toFixed(2)} GB`
  if (n >= 1e6) return `${(n / 1e6).toFixed(0)} MB`
  return `${Math.max(1, Math.round(n / 1024))} KB`
}

/** Tamaño de descarga como lo publica el catálogo (MB decimales), para mostrar y confirmar. */
export function downloadSize(bytes: number): string {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(2).replace('.', ',')} GB` : `${Math.round(bytes / 1e6)} MB`
}

const LANGUAGES: Record<string, string> = { es: 'español', en: 'inglés', pt: 'portugués', fr: 'francés', de: 'alemán', it: 'italiano' }
export const languageLabel = (code: string | null | undefined): string => (code ? (LANGUAGES[code] ?? code) : 'idioma desconocido')

/** Atajo para detectar si dos estilos difieren (ignora nombre y preset). */
export function styleDiffers(a: Record<string, unknown>, b: Record<string, unknown>): boolean {
  return Object.keys(a).some((k) => k !== 'name' && k !== 'preset' && a[k] !== b[k])
}
