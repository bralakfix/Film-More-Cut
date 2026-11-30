import { describe, expect, it } from 'vitest'
import { maxPeak } from '../../app/ui/src/shared/peaks'

describe('maxPeak', () => {
  it('devuelve el mayor pico o el mínimo', () => {
    expect(maxPeak([0.1, 0.7, 0.3], 0.05)).toBe(0.7)
    expect(maxPeak([0.01, 0.02], 0.05)).toBe(0.05)
    expect(maxPeak([], 0.01)).toBe(0.01)
  })

  it('aguanta los picos de un video de horas (a 100 por segundo, 2 h 44 min son ~1 millón)', () => {
    const peaks = new Array<number>(986_000).fill(0.2)
    peaks[500_000] = 0.9
    expect(() => Math.max(...peaks, 0.05)).toThrow(RangeError) // lo que había: desbordaba la pila
    expect(maxPeak(peaks, 0.05)).toBe(0.9)
  })
})
