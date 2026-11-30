import { afterEach, describe, expect, it, vi } from 'vitest'
import { latestPerFrame } from '../../app/ui/src/modules/timeline/latestPerFrame'

describe('Línea de tiempo en equipos lentos (A9)', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('P1: muchos movimientos del ratón en un fotograma dan un solo render, con el último valor', () => {
    const frames: (() => void)[] = []
    const applied: number[] = []
    const f = latestPerFrame<number>((v) => applied.push(v), (cb) => frames.push(cb), () => undefined)
    for (let i = 1; i <= 10; i++) f.push(i)
    expect(frames).toHaveLength(1)
    frames[0]()
    expect(applied).toEqual([10])
    f.push(11)
    expect(frames).toHaveLength(2) // el siguiente fotograma vuelve a programarse
  })

  it('P1: al soltar se descarta lo pendiente', () => {
    const cancelled: number[] = []
    const f = latestPerFrame<number>(() => undefined, () => 7, (id) => cancelled.push(id))
    f.push(1)
    f.cancel()
    f.cancel() // dos veces no cancela nada más
    expect(cancelled).toEqual([7])
  })

  it('P3: el máximo de la forma de onda se calcula una vez por medio y se comparte', async () => {
    vi.stubGlobal('window', { vedit: { apiBase: '', token: '' } })
    const fetch = vi.fn(async () => ({ ok: true, json: async () => ({ peaks: [0.1, 0.9, 0.3] }) }))
    vi.stubGlobal('fetch', fetch)
    const { loadPeaks } = await import('../../app/ui/src/modules/timeline/ClipView')
    const a = await loadPeaks('m-p3')
    const b = await loadPeaks('m-p3')
    expect(a).toBe(b)
    expect(a.max).toBe(0.9)
    expect(fetch).toHaveBeenCalledTimes(1)
  })
})

describe('Regla de la línea de tiempo (A9-P2)', () => {
  it('solo dibuja lo visible más un margen, por bloques', async () => {
    const { rulerWindow, rulerTicks } = await import('../../app/ui/src/modules/timeline/math')
    expect(rulerWindow(0, 1000, 288_000)).toEqual([0, 4000])
    expect(rulerWindow(150_500, 1000, 288_000)).toEqual([149_000, 153_000]) // la vista (150 500–151 500) queda dentro
    expect(rulerWindow(287_500, 1000, 288_000)).toEqual([286_000, 288_000]) // no pasa del final
    expect(rulerWindow(1_200, 1000, 288_000)).toEqual(rulerWindow(1_900, 1000, 288_000)) // mismo bloque: misma regla
    // 2 h a 40 px/s: miles de marcas enteras frente a unas decenas en la ventana.
    const F = 705_600_000
    const all = rulerTicks(40, 0, (288_000 / 40) * F).length
    const [a, b] = rulerWindow(150_500, 1000, 288_000)
    const shown = rulerTicks(40, (a / 40) * F, (b / 40) * F)
    expect(all).toBeGreaterThan(5000)
    expect(shown.length).toBeLessThan(150)
    expect(shown.every((t) => t.t >= (a / 40) * F - 5 * F)).toBe(true)
  })
})

describe('Clips montados (A9-P2)', () => {
  it('solo los del tramo visible y siempre los que se arrastran', async () => {
    const { visibleClips } = await import('../../app/ui/src/modules/timeline/math')
    const F = 705_600_000
    const clips = Array.from({ length: 500 }, (_, i) => ({ id: `c${i}`, timeline_start: i * 10 * F, duration: 10 * F }))
    // 40 px/s: cada clip mide 400 px. Tramo 4000–8000 px = clips 9 a 20 (los bordes que se tocan cuentan).
    const shown = visibleClips(clips, 40, 4000, 8000, new Set(['c499']))
    expect(shown.map((c) => c.id)).toEqual([...Array.from({ length: 12 }, (_, i) => `c${i + 9}`), 'c499'])
    expect(visibleClips(clips, 40, 4000, 8000, new Set()).length).toBe(12)
  })
})

describe('Recuadro de selección', () => {
  it('selecciona lo que toca en las pistas cubiertas, con su grupo, en cualquier dirección', async () => {
    const { clipsInBox } = await import('../../app/ui/src/modules/timeline/math')
    const F = 705_600_000
    const c = (id: string, s: number, d: number, group?: string) => ({ id, timeline_start: s * F, duration: d * F, group })
    const tracks = [
      { clips: [c('v1', 0, 5), c('v2', 5, 5), c('v3', 20, 5, 'g')] },
      { clips: [c('a1', 0, 5), c('a2', 12, 3)] },
      { clips: [c('t1', 6, 2), c('t2', 30, 2, 'g')] },
    ]
    expect(clipsInBox(tracks, 4 * F, 13 * F, 0, 1).sort()).toEqual(['a1', 'a2', 'v1', 'v2'])
    expect(clipsInBox(tracks, 13 * F, 4 * F, 1, 0).sort()).toEqual(['a1', 'a2', 'v1', 'v2']) // de derecha a izquierda
    expect(clipsInBox(tracks, 7 * F, 7.5 * F, 2, 2)).toEqual(['t1']) // solo la pista de texto
    expect(clipsInBox(tracks, 21 * F, 22 * F, 0, 0).sort()).toEqual(['t2', 'v3']) // su grupo entero
    expect(clipsInBox(tracks, 10 * F, 11 * F, 0, 1)).toEqual([]) // hueco: nada (los bordes justos no cuentan)
  })
})
