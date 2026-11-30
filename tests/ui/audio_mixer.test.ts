import { describe, expect, it } from 'vitest'
import type { MediaItem, Track } from '../../app/ui/src/api/types'
import { METER_FLOOR_DB, dbText, meterFraction, meterStep, mixerTracks, peakDb } from '../../app/ui/src/modules/audio/mixerMath'

describe('mezclador', () => {
  it('saca las pistas con sonido', () => {
    const media = new Map([
      ['con', { id: 'con', kind: 'video', probe: { audio: { codec: 'aac' } } } as unknown as MediaItem],
      ['sin', { id: 'sin', kind: 'video', probe: {} } as unknown as MediaItem],
    ])
    const tracks = [
      { id: 'v1', kind: 'video', clips: [{ id: 'a', media_id: 'con', timeline_start: 0, duration: 1 }] },
      { id: 'v2', kind: 'video', clips: [{ id: 'b', media_id: 'sin', timeline_start: 0, duration: 1 }] },
      { id: 'g', kind: 'graphics', clips: [] },
      { id: 'm', kind: 'music', clips: [] },
      { id: 'c', kind: 'caption', clips: [] },
    ] as unknown as Track[]
    expect(mixerTracks(tracks, media).map((t) => t.id)).toEqual(['v1', 'm'])
  })

  it('el medidor sube al instante y baja despacio', () => {
    expect(peakDb(1)).toBe(0)
    expect(peakDb(0.5)).toBeCloseTo(-6.02, 2)
    expect(peakDb(0)).toBe(METER_FLOOR_DB)
    expect(meterFraction(-30)).toBe(0.5)
    expect(meterFraction(3)).toBe(1)
    expect(meterStep(-40, 0.5, 0.05)).toBeCloseTo(-6.02, 2) // un pico nuevo se ve enseguida
    expect(meterStep(-6, 0, 0.5)).toBe(-18) // en silencio cae 24 dB por segundo
    expect(meterStep(-59, 0, 1)).toBe(METER_FLOOR_DB)
  })

  it('escribe los dB', () => {
    expect(dbText(-3.5)).toBe('−3,5 dB')
    expect(dbText(0)).toBe('0 dB')
    expect(dbText(2)).toBe('+2 dB')
  })
})
