import { describe, expect, it } from 'vitest'
import cases from '../fixtures/timebase_cases.json'
import {
  FLICKS_PER_SECOND,
  flicksToFrames,
  formatTimecode,
  framesToFlicks,
  isExactRate,
  parseRate,
  samplesToFlicks,
} from '../../app/ui/src/shared/timebase'

describe('base temporal (paridad con Python)', () => {
  it('usa la misma constante', () => {
    expect(FLICKS_PER_SECOND).toBe(cases.flicks_per_second)
  })

  it.each(cases.frame_rates)('fotogramas a $rate', (c) => {
    const rate = parseRate(c.rate)
    expect(isExactRate(rate)).toBe(true)
    expect(framesToFlicks(1, rate)).toBe(c.frame_flicks)
    expect(framesToFlicks(1000, rate)).toBe(c.frame_1000)
    expect(flicksToFrames(c.frame_1000, rate)).toBe(1000)
  })

  it.each(cases.sample_rates)('muestras a $rate Hz', (c) => {
    expect(samplesToFlicks(1, c.rate)).toBe(c.sample_flicks)
  })

  it.each(cases.timecodes)('timecode $tc', (c) => {
    expect(formatTimecode(c.flicks, parseRate(c.rate))).toBe(c.tc)
  })

  it('ida y vuelta exacta con 10 horas a 29.97', () => {
    const rate = parseRate('30000/1001')
    const frames = 10 * 3600 * 30
    expect(flicksToFrames(framesToFlicks(frames, rate), rate)).toBe(frames)
    expect(framesToFlicks(frames, rate)).toBeLessThan(Number.MAX_SAFE_INTEGER)
  })

  it('tolera tiempos con decimales (relojes del navegador) sin lanzar excepciones', () => {
    const rate = parseRate('30')
    const frame = 23_520_000
    expect(formatTimecode(frame * 5 + 0.0005255, rate)).toBe('00:00:00:05')
    expect(flicksToFrames(frame * 3 + 1234.7, rate)).toBe(3)
    expect(framesToFlicks(2.4, rate)).toBe(frame * 2)
    expect(samplesToFlicks(100.2, 48000)).toBe(100 * 14700)
  })

  it('rechaza frecuencias no válidas', () => {
    expect(() => parseRate('0')).toThrow()
    expect(() => parseRate('abc')).toThrow()
  })
})
