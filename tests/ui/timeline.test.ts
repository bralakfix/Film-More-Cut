import { describe, expect, it } from 'vitest'
import type { Clip, Track } from '../../app/ui/src/api/types'
import {
  canPlace, clampTrim, fitZoom, flicksToPx, neighbours, pxToFlicks, rulerTicks, snapFrame, snapMove, snapTargets,
  snapTime, timelineEnd,
} from '../../app/ui/src/modules/timeline/math'
import { FLICKS_PER_SECOND as F, parseRate } from '../../app/ui/src/shared/timebase'

const rate = parseRate('30')
const FRAME = F / 30
const clip = (id: string, startS: number, durS: number, sourceInS = 0): Clip => ({
  id, media_id: 'm', source_in: sourceInS * F, timeline_start: startS * F, duration: durS * F,
})
const track = (...clips: Clip[]): Track => ({ id: 't', kind: 'video', clips })

describe('conversión píxel ↔ tiempo', () => {
  it('ida y vuelta con distintos zooms', () => {
    for (const zoom of [10, 80, 400]) {
      expect(flicksToPx(2 * F, zoom)).toBe(2 * zoom)
      expect(pxToFlicks(flicksToPx(3 * F, zoom), zoom)).toBe(3 * F)
    }
  })
  it('ajusta a fotogramas', () => {
    expect(snapFrame(FRAME * 2.4, rate)).toBe(FRAME * 2)
    expect(snapFrame(FRAME * 2.6, rate)).toBe(FRAME * 3)
  })
})

describe('colocación y vecinos', () => {
  const tr = track(clip('a', 0, 2), clip('b', 4, 2))
  it('detecta solapes y admite bordes que se tocan', () => {
    expect(canPlace(tr, 2 * F, 2 * F)).toBe(true) // justo entre a y b
    expect(canPlace(tr, 1 * F, 2 * F)).toBe(false)
    expect(canPlace(tr, 3 * F, 2 * F)).toBe(false)
    expect(canPlace(tr, -1, F)).toBe(false)
    expect(canPlace(tr, F, F, new Set(['a']))).toBe(true) // ignorando el propio clip arrastrado
  })
  it('calcula vecinos', () => {
    expect(neighbours(tr, tr.clips[0])).toEqual({ prevEnd: 0, nextStart: 4 * F })
    expect(neighbours(tr, tr.clips[1])).toEqual({ prevEnd: 2 * F, nextStart: Infinity })
  })
  it('fin de la línea de tiempo', () => {
    expect(timelineEnd([tr, track(clip('c', 5, 3))])).toBe(8 * F)
    expect(timelineEnd([])).toBe(0)
  })
})

describe('imanes', () => {
  const tracks = [track(clip('a', 0, 2), clip('b', 4, 2))]
  it('objetivos: 0, cabezal y bordes de los clips no arrastrados', () => {
    expect(snapTargets(tracks, new Set(['a']), 3 * F).sort((x, y) => x - y)).toEqual([0, 3 * F, 4 * F, 6 * F])
  })
  it('también los marcadores (los del ritmo, por ejemplo)', () => {
    const beats = [{ time: 1.5 * F }, { time: 7 * F }]
    expect(snapTargets(tracks, new Set(['a']), 3 * F, beats).sort((x, y) => x - y)).toEqual([0, 1.5 * F, 3 * F, 4 * F, 6 * F, 7 * F])
    expect(snapMove([clip('a', 0, 2)], 1.47 * F, snapTargets(tracks, new Set(['a']), -1, beats), 0.1 * F, { num: 30, den: 1 })).toBe(1.5 * F)
  })
  it('pega al objetivo más cercano dentro del umbral', () => {
    expect(snapTime(1.98 * F, [2 * F, 4 * F], 0.05 * F)).toBe(2 * F)
    expect(snapTime(1.5 * F, [2 * F], 0.05 * F)).toBe(1.5 * F)
  })
  it('un bloque se pega por cualquiera de sus bordes y se alinea a fotogramas', () => {
    const moving = [clip('x', 10, 1)] // borde final en 11 s
    const dt = snapMove(moving, 2.97 * F, [14 * F], 0.1 * F, rate) // el final llegaría a 13.97 → se pega a 14
    expect(moving[0].timeline_start + dt).toBe(13 * F)
    expect(snapMove(moving, 2.5 * F + 123, [], 0.1 * F, rate) % FRAME).toBe(0)
  })
  it('no permite empezar antes de cero', () => {
    expect(snapMove([clip('x', 1, 1)], -5 * F, [], 0, rate)).toBe(-1 * F)
  })
})

describe('límites de recorte (como el backend)', () => {
  const c = clip('c', 2, 4, 1) // en la línea 2–6 s, origen 1–5 s
  const lim = { rate, mediaDuration: 10 * F, prevEnd: 1 * F, nextStart: 8 * F }
  it('inicio: no pasa del vecino anterior ni del material disponible', () => {
    expect(clampTrim(c, 'start', 0, lim)).toBe(1 * F) // vecino en 1 s (el material permitiría 1 s)
    expect(clampTrim(c, 'start', 0, { ...lim, prevEnd: 0 })).toBe(1 * F) // source_in=1 s → máximo 1 s hacia atrás
    expect(clampTrim(c, 'start', 3 * F, lim)).toBe(3 * F)
    expect(clampTrim(c, 'start', 99 * F, lim)).toBe(6 * F - FRAME) // queda un fotograma
  })
  it('final: no pasa del vecino siguiente ni del final del medio', () => {
    expect(clampTrim(c, 'end', 20 * F, lim)).toBe(8 * F)
    expect(clampTrim(c, 'end', 20 * F, { ...lim, nextStart: Infinity })).toBe(11 * F) // 2 + (10-1)
    expect(clampTrim(c, 'end', 0, lim)).toBe(2 * F + FRAME)
  })
  it('las imágenes no tienen límite de material', () => {
    const img = { ...c, source_in: 0 }
    expect(clampTrim(img, 'end', 60 * F, { ...lim, mediaDuration: null, nextStart: Infinity })).toBe(60 * F)
    expect(clampTrim(img, 'start', 1.5 * F, { ...lim, mediaDuration: null, prevEnd: 1 * F })).toBe(1.5 * F)
  })
})

describe('regla de tiempo', () => {
  it('elige un paso que deja ≥ 90 px entre marcas principales', () => {
    for (const zoom of [5, 20, 80, 300]) {
      const ticks = rulerTicks(zoom, 0, 120 * F).filter((t) => t.major)
      const gaps = ticks.slice(1).map((t, i) => flicksToPx(t.t - ticks[i].t, zoom))
      expect(Math.min(...gaps)).toBeGreaterThanOrEqual(89)
    }
  })
  it('etiquetas legibles', () => {
    const labels = rulerTicks(80, 0, 12 * F).filter((t) => t.label).map((t) => t.label)
    expect(labels.slice(0, 3)).toEqual(['0:00', '0:02', '0:04'])
  })
  it('ajusta el zoom a la duración', () => {
    expect(fitZoom(60 * F, 1040)).toBeCloseTo(16.67, 1)
    expect(fitZoom(0, 1040)).toBe(400)
  })
})
