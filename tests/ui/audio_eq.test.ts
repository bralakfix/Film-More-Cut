import { describe, expect, it } from 'vitest'
import { bandDb, curvePath, type EqBand, freqToX, newBand, panLabel, responseDb, xToFreq } from '../../app/ui/src/modules/audio/eq'

// Las mismas bandas que tests/python/test_audio_eq_pan.py, donde FFmpeg se midió contra esta fórmula (±0,3 dB).
const BANDS: EqBand[] = [
  { type: 'lowshelf', freq: 150, gain: -6, q: 1 },
  { type: 'peak', freq: 1000, gain: 8, q: 2 },
  { type: 'peak', freq: 3500, gain: -10, q: 4 },
  { type: 'highshelf', freq: 8000, gain: 5, q: 1 },
]

describe('ecualizador paramétrico', () => {
  it('la curva es la misma que la de la exportación (valores de la fórmula en Python)', () => {
    const expected: [number, number[]][] = [
      [60, [-5.839, 0.0083, -0.0002, 0]],
      [1000, [-0.0033, 8, -0.0712, 0.0009]],
      [3500, [0, 0.2068, -10, 0.1362]],
      [12000, [0, 0.0099, -0.0467, 4.4801]],
    ]
    for (const [f, perBand] of expected) {
      BANDS.forEach((b, i) => expect(bandDb(b, f)).toBeCloseTo(perBand[i], 3))
    }
    expect(responseDb(BANDS, 1000)).toBeCloseTo(7.9264, 3)
    expect(responseDb([{ type: 'peak', freq: 1000, gain: 0, q: 1 }], 1000)).toBe(0)
  })

  it('escala logarítmica, trazo y bandas nuevas', () => {
    expect(freqToX(20)).toBe(0)
    expect(freqToX(20000)).toBeCloseTo(1, 9)
    expect(xToFreq(freqToX(1234))).toBeCloseTo(1234, 6)
    const path = curvePath([], 320, 100, 18, 4)
    expect(path).toBe('M0.0,50.0 L80.0,50.0 L160.0,50.0 L240.0,50.0 L320.0,50.0') // plano: 0 dB en el centro
    expect(newBand([]).freq).toBe(1000)
    expect(newBand([{ type: 'peak', freq: 1000, gain: 3, q: 1 }]).freq).toBe(12000) // lo más lejos en octavas
  })

  it('nombra la panorámica', () => {
    expect(panLabel(0)).toBe('Centro')
    expect(panLabel(-0.35)).toBe('35 % izquierda')
    expect(panLabel(1)).toBe('100 % derecha')
  })
})
