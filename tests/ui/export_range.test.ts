import { describe, expect, it } from 'vitest'
import { estimateText, parseTimecode, selectionSpan, spanProblem } from '../../app/ui/src/modules/export/range'
import { formatTimecode, framesToFlicks } from '../../app/ui/src/shared/timebase'

const F = 705_600_000
const R30 = { num: 30, den: 1 }
const NTSC = { num: 30000, den: 1001 }

describe('tramo de la exportación', () => {
  it('los clips seleccionados dan su envolvente, en cualquier pista', () => {
    const tracks = [
      { clips: [{ id: 'a', timeline_start: 0, duration: 2 * F }, { id: 'b', timeline_start: 5 * F, duration: F }] },
      { clips: [{ id: 'c', timeline_start: 3 * F, duration: 4 * F }] },
    ]
    expect(selectionSpan(tracks, new Set(['b', 'c']))).toEqual({ start: 3 * F, end: 7 * F })
    expect(selectionSpan(tracks, new Set(['a']))).toEqual({ start: 0, end: 2 * F })
    expect(selectionSpan(tracks, new Set())).toBeNull()
  })

  it('lee los códigos de tiempo del visor y vuelve a escribirlos igual', () => {
    expect(parseTimecode('00:00:02:15', R30)).toBe(framesToFlicks(75, R30))
    expect(parseTimecode('01:02:15', R30)).toBe(framesToFlicks(62 * 30 + 15, R30))
    for (const rate of [R30, NTSC]) {
      const t = framesToFlicks(12345, rate)
      expect(parseTimecode(formatTimecode(t, rate), rate)).toBe(t)
    }
    for (const bad of ['', '2,5', '00:61:00:00', '00:00:00:30', '1:2', 'aa:bb:cc', '00:00:01:-1']) {
      expect(parseTimecode(bad, R30)).toBeNull()
    }
  })

  it('explica por qué un tramo no vale', () => {
    expect(spanProblem(null, 10 * F)).toMatch(/HH:MM:SS:FF/)
    expect(spanProblem({ start: 11 * F, end: 12 * F }, 10 * F)).toMatch(/entrada está fuera/)
    expect(spanProblem({ start: 4 * F, end: 4 * F }, 10 * F)).toMatch(/después de la entrada/)
    expect(spanProblem({ start: 4 * F, end: 11 * F }, 10 * F)).toMatch(/final del montaje/)
    expect(spanProblem({ start: 4 * F, end: 10 * F }, 10 * F)).toBeNull()
  })

  it('el tamaño estimado es exacto sin margen y con margen si no', () => {
    expect(estimateText({ method: 'bitrate', bytes: 5 * 2 ** 20, low: 5 * 2 ** 20, high: 5 * 2 ** 20, duration_s: 10 })).toBe('5,0 MB')
    expect(estimateText({ method: 'samples', bytes: 300 * 2 ** 20, low: 240 * 2 ** 20, high: 2 ** 30, duration_s: 60 })).toBe(
      '≈ 300,0 MB (entre 240,0 MB y 1,00 GB)',
    )
    expect(estimateText({ method: null, duration_s: 4 })).toBe('')
  })
})
