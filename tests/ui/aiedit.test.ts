import { describe, expect, it } from 'vitest'
import type { AiOp, AiCategory } from '../../app/ui/src/api/types'
import {
  acceptedRanges, confidenceTone, filterOps, formatClock, formatDuration, selectionSummary, skipTarget, suggestedIds,
} from '../../app/ui/src/modules/ai-edit/helpers'
import { FLICKS_PER_SECOND as F } from '../../app/ui/src/shared/timebase'

const op = (id: string, category: AiCategory, startS: number, endS: number, confidence: number, status: AiOp['status'] = 'proposed'): AiOp => ({
  id, op: 'remove_range', category, confidence, status, reason: 'x', depends_on: [], origin: 'ai_suggested',
  source_ref: { media_id: 'm', start: Math.round(startS * F), end: Math.round(endS * F) },
  params: { kind: 'k', text: 't', needs_review: confidence < 0.6, notes: [] },
})

const OPS = [
  op('a', 'silence', 0, 1, 0.9),
  op('b', 'filler', 2, 2.5, 0.85),
  op('c', 'repetition', 3, 3.5, 0.5),
  op('d', 'false_start', 4, 5, 0.75, 'accepted'),
  op('e', 'silence', 6, 7, 0.4, 'rejected'),
]
const ALL = new Set<AiCategory>(['silence', 'filler', 'repetition', 'false_start'])

describe('filtros', () => {
  it('filtra por categoría, confianza mínima y «solo para revisar»', () => {
    const f = { categories: ALL, minConfidence: 0, onlyReview: false, reviewBelow: 0.6 }
    expect(filterOps(OPS, f)).toHaveLength(5)
    expect(filterOps(OPS, { ...f, categories: new Set<AiCategory>(['silence']) }).map((o) => o.id)).toEqual(['a', 'e'])
    expect(filterOps(OPS, { ...f, minConfidence: 0.8 }).map((o) => o.id)).toEqual(['a', 'b'])
    expect(filterOps(OPS, { ...f, onlyReview: true }).map((o) => o.id)).toEqual(['c', 'e'])
    expect(filterOps(OPS, { ...f, categories: new Set(), minConfidence: 0 })).toEqual([])
  })

  it('la confianza se clasifica respecto al umbral de revisión', () => {
    expect(confidenceTone(0.95, 0.6)).toBe('high')
    expect(confidenceTone(0.7, 0.6)).toBe('mid')
    expect(confidenceTone(0.59, 0.6)).toBe('low')
    expect(confidenceTone(0.8, 0.7)).toBe('mid') // con umbral estricto, 0,8 ya no es «alta»
  })
})

describe('selección', () => {
  it('sugiere solo los pendientes con confianza suficiente', () => {
    expect(suggestedIds(OPS, 0.8)).toEqual(['a', 'b'])
    expect(suggestedIds(OPS, 0.95)).toEqual([])
  })

  it('resume lo aceptado: cuántos, cuántos segundos y cuántos conviene revisar', () => {
    const ops = OPS.map((o) => (o.id === 'c' ? { ...o, status: 'accepted' as const } : o))
    const s = selectionSummary(ops, 0.6)
    expect(s).toMatchObject({ accepted: 2, rejected: 1, pending: 2, acceptedNeedingReview: 1 })
    expect(s.acceptedSeconds).toBeCloseTo(1.5)
  })
})

describe('rangos de la línea de tiempo', () => {
  const timeline: Record<string, [number, number][]> = {
    a: [[0, F]],
    b: [[2 * F, 2.5 * F]],
    d: [[4 * F, 5 * F], [4.5 * F, 6 * F]], // dos clips con el mismo medio que se solapan
  }
  it('une los tramos de los cambios aceptados y deja fuera el resto', () => {
    const ops = OPS.map((o) => (o.id === 'a' ? { ...o, status: 'accepted' as const } : o))
    expect(acceptedRanges(ops, timeline)).toEqual([[0, F], [4 * F, 6 * F]])
    expect(acceptedRanges(OPS, {})).toEqual([])
  })

  it('al reproducir, un instante dentro de un tramo salta a su final', () => {
    const ranges: [number, number][] = [[F, 2 * F], [5 * F, 6 * F]]
    expect(skipTarget(ranges, 0.5 * F)).toBeNull()
    expect(skipTarget(ranges, F)).toBe(2 * F)
    expect(skipTarget(ranges, 1.99 * F)).toBe(2 * F)
    expect(skipTarget(ranges, 2 * F)).toBeNull() // el final es exclusivo
    expect(skipTarget(ranges, 5.5 * F)).toBe(6 * F)
    expect(skipTarget([], 3 * F)).toBeNull()
  })
})

describe('formato', () => {
  it('duraciones y reloj en español', () => {
    expect(formatDuration(1.5)).toBe('1,50 s')
    expect(formatDuration(12.34)).toBe('12,3 s')
    expect(formatDuration(125)).toBe('2 min 5 s')
    expect(formatClock(0)).toBe('0:00,0')
    expect(formatClock(75.25 * F)).toBe('1:15,3')
  })
})
