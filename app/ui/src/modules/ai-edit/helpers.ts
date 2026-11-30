// Funciones puras del panel de edición con IA (sin DOM): filtros, resumen de la selección y rangos a saltar.
import type { AiCategory, AiOp, AiOpStatus } from '../../api/types'
import { FLICKS_PER_SECOND as F } from '../../shared/timebase'

export const CATEGORY_LABEL: Record<AiCategory, string> = {
  silence: 'Pausa',
  filler: 'Muletilla',
  repetition: 'Repetición',
  false_start: 'Falso arranque',
}
export const CATEGORIES = Object.keys(CATEGORY_LABEL) as AiCategory[]

export interface OpFilter {
  categories: ReadonlySet<AiCategory>
  /** Muestra solo los cambios con al menos esta confianza (0–1). */
  minConfidence: number
  /** Solo los que el análisis marcó «para revisar» (confianza por debajo del umbral de revisión). */
  onlyReview: boolean
  reviewBelow: number
}

export const opSeconds = (op: AiOp): number => (op.source_ref.end - op.source_ref.start) / F

export function filterOps(ops: AiOp[], f: OpFilter): AiOp[] {
  return ops.filter(
    (o) =>
      f.categories.has(o.category) &&
      o.confidence >= f.minConfidence &&
      (!f.onlyReview || o.confidence < f.reviewBelow),
  )
}

export type ConfidenceTone = 'high' | 'mid' | 'low'

export function confidenceTone(confidence: number, reviewBelow: number): ConfidenceTone {
  if (confidence >= Math.max(0.85, reviewBelow + 0.2)) return 'high'
  return confidence >= reviewBelow ? 'mid' : 'low'
}

/** Cambios aún sin decidir cuya confianza alcanza el umbral: los que «Aceptar los seguros» marcaría. */
export function suggestedIds(ops: AiOp[], threshold: number): string[] {
  return ops.filter((o) => o.status === 'proposed' && o.confidence >= threshold).map((o) => o.id)
}

export interface SelectionSummary {
  accepted: number
  rejected: number
  pending: number
  acceptedSeconds: number
  /** Cambios aceptados que el análisis marcó para revisar: conviene mirarlos antes de aplicar. */
  acceptedNeedingReview: number
}

export function selectionSummary(ops: AiOp[], reviewBelow: number): SelectionSummary {
  const out: SelectionSummary = { accepted: 0, rejected: 0, pending: 0, acceptedSeconds: 0, acceptedNeedingReview: 0 }
  for (const o of ops) {
    if (o.status === 'accepted') {
      out.accepted++
      out.acceptedSeconds += opSeconds(o)
      if (o.confidence < reviewBelow) out.acceptedNeedingReview++
    } else if (o.status === 'rejected') out.rejected++
    else if (o.status === 'proposed') out.pending++
  }
  return out
}

/** Tramos de la línea de tiempo que quitaría el plan con los cambios aceptados (unidos y ordenados). */
export function acceptedRanges(ops: AiOp[], timeline: Record<string, [number, number][]>): [number, number][] {
  const all = ops
    .filter((o) => o.status === 'accepted')
    .flatMap((o) => timeline[o.id] ?? [])
    .sort((a, b) => a[0] - b[0])
  const merged: [number, number][] = []
  for (const [s, e] of all) {
    const last = merged[merged.length - 1]
    if (last && s <= last[1]) last[1] = Math.max(last[1], e)
    else merged.push([s, e])
  }
  return merged
}

export { skipTarget } from '../../render/playerMath'

export function formatDuration(seconds: number): string {
  if (seconds >= 60) {
    const m = Math.floor(seconds / 60)
    return `${m} min ${Math.round(seconds - m * 60)} s`
  }
  return `${seconds.toFixed(seconds < 10 ? 2 : 1).replace('.', ',')} s`
}

/** Mm:ss,d de un instante en flicks. */
export function formatClock(flicks: number): string {
  const total = Math.max(0, flicks) / F
  const m = Math.floor(total / 60)
  const s = total - m * 60
  return `${m}:${s.toFixed(1).padStart(4, '0').replace('.', ',')}`
}

export const STATUS_LABEL: Record<AiOpStatus, string> = {
  proposed: 'Pendiente',
  accepted: 'Aceptado',
  rejected: 'Rechazado',
  applied: 'Aplicado',
  reverted: 'Deshecho',
}
