import { describe, expect, it } from 'vitest'
import type { Job } from '../../app/ui/src/api/types'
import {
  checkRanges, chronologicalIds, clock, isManualOrder, isRunning, isSaved, jobForMedia, keepSelection, lengthError,
  moveId, parseClock, pickSearch, rangesText, selectedInOrder, toUiError, topError, waveMarks, type HighlightItem,
  type HighlightSearch,
} from '../../app/ui/src/modules/preview/highlights'

const F = 705_600_000
const item = (id: string, a: number, b: number, extra: Partial<HighlightItem> = {}): HighlightItem => ({
  id, start: a * F, end: b * F, center: ((a + b) / 2) * F, length_s: b - a, score: 0.5, text: '', reasons: [], ...extra,
})
const search = (over: Partial<HighlightSearch> = {}): HighlightSearch => ({
  id: 's1', media_id: 'm', seconds: 1, with_transcript: false, notes: [], highlights: [], ...over,
})
const job = (over: Partial<Job>): Job => ({ id: 'j', type: 'highlights.find', status: 'done', created_at: '', params: {}, progress: 0, ...over })

describe('tiempos', () => {
  it('se escriben y se leen en m:ss y h:mm:ss', () => {
    expect(clock(65)).toBe('1:05')
    expect(clock(3725)).toBe('1:02:05')
    expect(parseClock('1:05')).toBe(65)
    expect(parseClock('1:02:05')).toBe(3725)
    expect(parseClock('45')).toBe(45)
    expect(parseClock('1:05,5')).toBe(65.5)
    expect(parseClock('1:05.5')).toBe(65.5)
    for (const bad of ['', 'abc', '1:75', '1::2', '-3', '1:2:3:4']) expect(parseClock(bad)).toBeNull()
  })
})

describe('validación previa (mismas reglas que el servicio)', () => {
  const D = 600 * F
  it('cuántos y cuánto dura cada uno', () => {
    expect(topError(1)).toBeNull()
    expect(topError(80)).toBeNull()
    expect(topError(0)).toMatch(/entre 1 y 80/)
    expect(topError(81)).toMatch(/entre 1 y 80/)
    expect(topError(2.5)).not.toBeNull()
    expect(lengthError(5)).toBeNull()
    expect(lengthError(300)).toBeNull()
    expect(lengthError(4.9)).toMatch(/5 segundos y 5 minutos/)
    expect(lengthError(301)).not.toBeNull()
    expect(lengthError(NaN)).not.toBeNull()
  })

  it('tramos: fuera del medio, cortos, solapados, contiguos y total', () => {
    const r = (a: number, b: number) => ({ start: a * F, end: b * F })
    expect(checkRanges([r(100, 200), r(300, 400)], D)).toEqual({ errors: new Map(), global: null, joined: 0 })
    expect(checkRanges([r(500, 700)], D).errors.get(0)).toMatch(/dentro del medio/)
    expect(checkRanges([r(50, 40)], D).errors.get(0)).toMatch(/empezar antes/)
    expect(checkRanges([r(0, 4)], D).errors.get(0)).toMatch(/menos de 5 s/)
    // el que pisa se marca a él, con el número del otro (posiciones del usuario, desde 1)
    const over = checkRanges([r(150, 300), r(100, 200)], D)
    expect(over.errors.get(0)).toBe('Pisa el tramo 2.')
    expect(over.errors.has(1)).toBe(false)
    expect(checkRanges([r(100, 200), r(200, 250)], D).joined).toBe(1)
    expect(checkRanges([r(0, 10), r(20, 29)], D).global).toMatch(/suman 19 s/)
    const many = Array.from({ length: 51 }, (_, i) => r(i * 10, i * 10 + 6))
    expect(checkRanges(many, D).global).toMatch(/como mucho 50/)
  })
})

describe('orden y selección', () => {
  const items = [item('b', 50, 60), item('a', 10, 20), item('c', 90, 100)]
  it('cronológico, mover arriba/abajo y orden manual', () => {
    expect(chronologicalIds(items)).toEqual(['a', 'b', 'c'])
    expect(moveId(['a', 'b', 'c'], 'c', -1)).toEqual(['a', 'c', 'b'])
    expect(moveId(['a', 'b', 'c'], 'a', -1)).toEqual(['a', 'b', 'c'])
    expect(moveId(['a', 'b', 'c'], 'c', 1)).toEqual(['a', 'b', 'c'])
    expect(moveId(['a', 'b', 'c'], 'x', 1)).toEqual(['a', 'b', 'c'])
    expect(isManualOrder(search())).toBe(false)
    expect(isManualOrder(search({ order: ['c', 'a', 'b'] }))).toBe(true)
  })

  it('la selección se conserva por id y se guarda en el orden mostrado', () => {
    const kept = keepSelection(new Set(['a', 'zz', 'c']), items)
    expect([...kept].sort()).toEqual(['a', 'c'])
    expect(selectedInOrder(items, new Set(['c', 'b']))).toEqual(['b', 'c'])
  })

  it('guardado solo si su sección sigue existiendo', () => {
    expect(isSaved(item('a', 0, 5, { section_id: 'sec1' }), new Set(['sec1']))).toBe(true)
    expect(isSaved(item('a', 0, 5, { section_id: 'sec1' }), new Set())).toBe(false)
    expect(isSaved(item('a', 0, 5), new Set(['sec1']))).toBe(false)
  })
})

describe('tareas y búsquedas', () => {
  it('la tarea de este medio es la más reciente con su media_id', () => {
    const jobs = [
      job({ id: '3', type: 'render.export' }),
      job({ id: '2', params: { media_id: 'otro' }, status: 'running' }),
      job({ id: '1', params: { media_id: 'm' }, status: 'running' }),
      job({ id: '0', params: { media_id: 'm' }, status: 'done' }),
    ]
    expect(jobForMedia(jobs, 'm')?.id).toBe('1')
    expect(isRunning(jobForMedia(jobs, 'm'))).toBe(true)
    expect(jobForMedia(jobs, 'nada')).toBeUndefined()
    expect(isRunning(undefined)).toBe(false)
  })

  it('se muestra la búsqueda elegida si existe; si no, la más reciente', () => {
    const list = [search({ id: 'nueva' }), search({ id: 'vieja' })]
    expect(pickSearch(list, 'vieja')?.id).toBe('vieja')
    expect(pickSearch(list, 'borrada')?.id).toBe('nueva')
    expect(pickSearch([], null)).toBeNull()
  })
})

describe('errores', () => {
  it('los de validación van junto a su fila; los inesperados, a la barra general', () => {
    const e = Object.assign(new Error('Pisa el momento 2'), { code: 'highlights.overlap' })
    expect(toUiError(e)).toEqual({ code: 'highlights.overlap', message: 'Pisa el momento 2', local: true })
    expect(toUiError(new Error('Failed to fetch')).local).toBe(false)
  })
})

describe('cabecera de la búsqueda', () => {
  it('dice dónde se analizó salvo si fue el medio entero', () => {
    expect(rangesText(search({ ranges: [[0, 600 * F]] }), 600 * F)).toBe('')
    expect(rangesText(search(), 600 * F)).toBe('') // búsquedas anteriores a los tramos
    expect(rangesText(search({ ranges: [[60 * F, 360 * F]] }), 600 * F)).toBe(' · en 1:00–6:00')
    expect(rangesText(search({ ranges: [[0, 10 * F], [20 * F, 40 * F]] }), 600 * F)).toBe(' · en 2 tramos')
  })
})

describe('marcas de la forma de onda', () => {
  it('pinta los momentos (los marcados aparte) y los tramos, salvo si es el medio entero', () => {
    const s = search({ ranges: [[0, 600 * F]], highlights: [item('a', 10, 20), item('b', 50, 60)] })
    const marks = waveMarks(s, new Set(['b']), [], 600 * F)
    expect(marks).toEqual([
      { start: 10, end: 20, kind: 'moment' },
      { start: 50, end: 60, kind: 'selected' },
    ])
    const ranged = waveMarks(search({ ranges: [[0, 100 * F], [200 * F, 300 * F]] }), new Set(), [], 600 * F)
    expect(ranged.filter((m) => m.kind === 'range')).toHaveLength(2)
    // un único tramo que empieza en 0 pero NO es el medio entero sí se pinta
    expect(waveMarks(search({ ranges: [[0, 100 * F]] }), new Set(), [], 600 * F)).toHaveLength(1)
    // mientras se configuran tramos nuevos, se pintan esos
    expect(waveMarks(null, new Set(), [{ start: 5 * F, end: 30 * F }], 600 * F)).toEqual([{ start: 5, end: 30, kind: 'range' }])
  })
})
