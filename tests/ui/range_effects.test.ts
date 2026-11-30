import { describe, expect, it } from 'vitest'
import { COLOR_PRESETS, defaultRange, listEffects, valueLabel } from '../../app/ui/src/modules/inspector/rangeEffects'

const S = 705_600_000

describe('efectos por tramo (etapa 12)', () => {
  it('el tramo inicial empieza en el cabezal y dura 2 s sin salir del clip', () => {
    expect(defaultRange(0, 10 * S, 3 * S, S)).toEqual([3 * S, 5 * S])
    expect(defaultRange(0, 4 * S, 3 * S, S)).toEqual([3 * S, 4 * S]) // recortado al final del clip
    expect(defaultRange(5 * S, 9 * S, 1 * S, S)).toEqual([5 * S, 7 * S]) // cabezal fuera: desde el principio
  })

  it('agrupa las piezas de un mismo efecto y da su tramo completo', () => {
    const tracks = [
      { clips: [
        { id: 'a', timeline_start: 2 * S, duration: S, params: { volume_db: -12 }, range_effects: [{ id: 'e1', kind: 'volume' as const }] },
        { id: 'b', timeline_start: 0, duration: 2 * S, params: { color: { exposure: 0.5 } }, range_effects: [{ id: 'e2', kind: 'color' as const }] },
      ] },
      { clips: [{ id: 'c', timeline_start: 2 * S, duration: S, params: { volume_db: -12 }, range_effects: [{ id: 'e1', kind: 'volume' as const }] }] },
    ]
    const list = listEffects(tracks)
    expect(list.map((e) => e.id)).toEqual(['e2', 'e1'])
    expect(list[1].clipIds).toEqual(['a', 'c'])
    expect([list[1].start, list[1].end]).toEqual([2 * S, 3 * S])
    expect(valueLabel(list[1])).toBe('-12 dB')
    expect(valueLabel(list[0])).toBe('exposición +0,5')
  })

  it('la velocidad se muestra en % y los ajustes de color son pasos pequeños y reversibles', () => {
    expect(valueLabel({ id: 'x', kind: 'speed', start: 0, end: 1, clipIds: [], value: 2 })).toBe('200 %')
    expect(COLOR_PRESETS.find((p) => p.key === 'bw')?.value).toEqual({ saturation: -100 })
  })
})
